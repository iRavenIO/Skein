"""Call records and `usage` (docs/08 · Call records)."""

import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from skein import Driver, capability
from skein.model.job import StepJob
from skein.sdk import DriverError
from skein.storage.store import open_store
from skein.worker.calls import CallLog
from tests.support.recording import LiveAsker

SPAN = "b" * 16


def job() -> StepJob:
    return StepJob(
        "r/1/run/1", "r", 1, 1, "run", "m:S", "h", {}, [], None, {}, {}, [], "w", 1.0, False,
        options={"logdir": "steps/0001-s/attempt-1"},
        log_context={"line": 7},
        traceparent=f"00-{'a' * 32}-{SPAN}-01",
    )  # fmt: skip


@pytest.fixture
def driver(tmp_path: Path) -> tuple[LiveAsker, CallLog, Any]:
    store = open_store(f"file://{tmp_path}", "r")
    log = CallLog(job(), store, lambda text: text.replace("hush", "***"))
    driver = LiveAsker()
    driver.recorder = log.recorder("asker")

    def written() -> list[dict[str, Any]]:
        text = (store.root / "steps/0001-s/attempt-1/calls.jsonl").read_text()
        return [json.loads(line) for line in text.splitlines()]

    return driver, log, written


def test_a_call(driver: tuple[LiveAsker, CallLog, Any]) -> None:
    asker, log, written = driver
    assert asker.ask("hi") == "HI"
    asker.ask("drop hi")
    first, second = written()
    assert first["binding"] == "asker" and first["capability"] == "ask" and first["line"] == 7
    assert (first["outcome"], first["kind"], first["retries"]) == ("ok", None, 0)
    assert (first["input_tokens"], first["output_tokens"]) == (10, 2)
    assert first["extra"] == {"request": "r1"} and first["dropped"] == []
    assert first["started"].endswith("Z") and first["duration_s"] >= 0
    assert first["branch"] is None and first["parent_span_id"] == SPAN
    assert first["span_id"] != second["span_id"] and len(first["span_id"]) == 16
    assert second["dropped"] == ["temperature"]
    assert log.metrics() == {"driver_calls": 2, "input_tokens": 20, "output_tokens": 4}


class Notes(Driver):
    """One capability for each pair of flags, and answers of several types."""

    @capability(read_only=True)
    def read(self, name: str) -> Any:
        return {"text": "é", "dict": {"a": 1}, "bytes": b"abc", "none": None, "path": Path("x/y")}[
            name
        ]

    @capability(idempotent=True)
    def put(self) -> list[int]:
        return [1, 2]

    @capability()
    def loop(self) -> list[Any]:
        endless: list[Any] = []
        endless.append(endless)
        return endless


def test_the_size_of_an_answer(tmp_path: Path, driver: tuple[LiveAsker, CallLog, Any]) -> None:
    _, log, written = driver
    notes = Notes()
    notes.recorder = log.recorder("notes")
    for name in ("text", "dict", "bytes", "none", "path"):
        notes.read(name)
    # Text and bytes as they are, anything else as its JSON.
    assert [record["result_bytes"] for record in written()] == [2, 8, 3, 0, 3]
    notes.loop()
    assert written()[-1]["result_bytes"] is None, "a call does not fail for its record"


def test_the_flags_of_a_capability(driver: tuple[LiveAsker, CallLog, Any]) -> None:
    _, log, written = driver
    notes = Notes()
    notes.recorder = log.recorder("notes")
    notes.read("text"), notes.put(), notes.loop()
    assert [record["flags"] for record in written()] == [
        {"read_only": True, "idempotent": True},
        {"read_only": False, "idempotent": True},
        {"read_only": False, "idempotent": False},
    ]


def test_the_once_key_of_a_call(tmp_path: Path) -> None:
    store = open_store(f"file://{tmp_path}", "r")
    for options in ({}, {"once": {"hash": "c" * 64}}):
        log = CallLog(replace(job(), options=options), store, str)
        asker = LiveAsker()
        asker.recorder = log.recorder("asker")
        asker.ask("hi")
        with pytest.raises(DriverError):
            asker.ask("fail")
        assert [record.once for record in log.records] == [options.get("once", {}).get("hash")] * 2
        assert [record.result_bytes for record in log.records] == [2, None]


def test_failing_calls(driver: tuple[LiveAsker, CallLog, Any]) -> None:
    asker, log, written = driver
    with pytest.raises(DriverError) as raised:
        asker.ask("fail")
    with pytest.raises(KeyError):
        asker.ask("bug")
    first, second = written()
    assert (first["outcome"], first["kind"], first["input_tokens"]) == ("error", "refusal", 10)
    assert (second["outcome"], second["kind"]) == ("error", "error")
    assert log.failed and log.has(raised.value) and not log.has(DriverError("another"))
    assert log.metrics()["driver_errors.refusal"] == 1


def test_a_retried_call_is_one_record(driver: tuple[LiveAsker, CallLog, Any]) -> None:
    asker, _, written = driver
    asker.call_retries = 2
    asker.ask("busy")
    (record,) = written()
    assert (record["outcome"], record["retries"], record["input_tokens"]) == ("ok", 1, 20)


def test_a_capability_that_calls_another_is_one_call(
    driver: tuple[LiveAsker, CallLog, Any],
) -> None:
    asker, _, written = driver
    asker.tell("hi")
    (record,) = written()
    assert record["capability"] == "tell" and record["input_tokens"] == 10


def test_usage_outside_a_call_and_without_a_run() -> None:
    asker = LiveAsker()
    assert asker.ask("hi") == "HI"  # no job: nothing is recorded
    with pytest.raises(RuntimeError, match="running capability call"):
        asker.usage(1, 1)


def test_records_are_masked(driver: tuple[LiveAsker, CallLog, Any]) -> None:
    asker, _, written = driver

    def ask(text: str) -> None:
        asker.usage(request="hush")

    from skein.sdk.calls import recorded

    with recorded(asker, "ask", asker.recorder):
        ask("x")
    assert written()[0]["extra"] == {"request": "***"}


def test_the_data_of_an_error(driver: tuple[LiveAsker, CallLog, Any], tmp_path: Path) -> None:
    from skein.sdk.calls import recorded

    asker, _, written = driver
    data = {"status": 404, "url": "/x?key=hush", "at": tmp_path, "hush": [{"a": "hush"}]}
    error = DriverError("no", kind="not_found", data=data)
    with pytest.raises(DriverError), recorded(asker, "ask", asker.recorder):
        raise error
    with pytest.raises(KeyError):
        asker.ask("bug")
    asker.ask("hi")
    first, second, third = written()
    assert first["kind"] == "not_found"
    assert first["error_data"] == {
        "status": 404,
        "url": "/x?key=***",
        "at": repr(tmp_path),
        "***": [{"a": "***"}],
    }
    assert second["error_data"] == {} and third["error_data"] == {}
    assert error.data == data  # the step still reads what the driver gave


def test_a_record_with_half_a_surrogate_pair_is_written(
    driver: tuple[LiveAsker, CallLog, Any],
) -> None:
    from skein.sdk.calls import recorded

    asker, _, written = driver
    with recorded(asker, "ask", asker.recorder):
        asker.usage(request="half \ud800")
    assert written()[0]["extra"] == {"request": "half \ud800"}


class Traced(Driver):
    """Keeps the trace that each try sees, at its begin and its end."""

    def __init__(self, gate: threading.Barrier | None = None) -> None:
        self.gate = gate
        self.seen: list[Any] = []

    @capability(idempotent=True)
    def ask(self, text: str) -> None:
        self.seen.append((text, self.trace))
        if self.gate is not None:
            self.gate.wait(5)
        self.seen.append((text, self.trace))
        if text == "busy" and len(self.seen) < 4:
            raise DriverError("too many", kind="rate_limit", retry_after_s=0)


def traced(tmp_path: Path, driver: Traced, given: StepJob) -> CallLog:
    log = CallLog(given, open_store(f"file://{tmp_path}", "r"), str)
    driver.recorder, driver.line_trace = log.recorder("asker"), given.traceparent
    return log


def test_a_driver_knows_the_trace_of_its_call(tmp_path: Path) -> None:
    driver = Traced()
    log = traced(tmp_path, driver, job())
    driver.call_retries = 2
    assert driver.trace is None
    driver.ask("busy")
    assert driver.trace is None
    (record,) = log.records
    assert record.retries == 1 and len(driver.seen) == 4
    for _, trace in driver.seen:
        assert (trace.trace_id, trace.span_id) == ("a" * 32, record.span_id)
        assert trace.traceparent == f"00-{'a' * 32}-{record.span_id}-01"


def test_two_calls_at_the_same_time_have_their_own_trace(tmp_path: Path) -> None:
    driver = Traced(threading.Barrier(2))
    log = traced(tmp_path, driver, job())
    threads = [threading.Thread(target=driver.ask, args=(text,)) for text in ("one", "two")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    spans: dict[str, set[str]] = {"one": set(), "two": set()}
    for text, trace in driver.seen:
        spans[text].add(trace.span_id)
    assert len(spans["one"]) == len(spans["two"]) == 1
    assert spans["one"] | spans["two"] == {record.span_id for record in log.records}
    assert len(log.records) == 2 and spans["one"] != spans["two"]


@pytest.mark.parametrize("given", [None, "", "not-a-trace"])
def test_a_call_without_a_trace(tmp_path: Path, given: str | None) -> None:
    driver = Traced()
    traced(tmp_path, driver, replace(job(), traceparent=given))
    driver.ask("hi")
    assert {trace for _, trace in driver.seen} == {None}
