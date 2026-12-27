"""The spans of a run, read from its journal and its call records (docs/17 · Tracing)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.model.spans import SPAN_KINDS, Span
from skein.storage.branches import branch_span
from skein.storage.spans import SpanReader, TracedRun, read_spans
from skein.storage.store import DirectoryStore
from tests.support.otherwise import otherwise_project

DRIVERS = '''from skein import Driver, capability
from skein.sdk import DriverError


class Model(Driver):
    @capability(idempotent=True)
    def ask(self, text: str) -> str:
        """Answer the second time."""
        asked = (self.store.get(text) or 0) + 1
        self.store.put(text, asked)
        if asked == 1:
            raise DriverError("busy", kind="unavailable")
        self.usage(input_tokens=3, output_tokens=5)
        return text.upper()

    @capability()
    def refuse(self) -> str:
        """Never answer."""
        raise DriverError("no such thing", kind="invalid_request")
'''
STEPS = '''from skein import Result, Retry, Then, then


@then("ask {x}", drivers={"model": ["ask"]}, outputs={"value": str})
def ask(ctx, x):
    """Ask."""
    return Result(0, outputs={"value": ctx.drivers.model.ask(x)})


@then("fail once", retry=Retry(attempts=2, delay="1ms"))
def fail_once(ctx):
    """Work the second time."""
    return Result(0) if ctx.attempt == 2 else Result(1, reason="error", message="not yet")


class Refused(Then):
    """Ask what the model refuses, and go on with a safe value."""

    pattern = "ask for a refusal"
    drivers = {"model": ["refuse"]}
    outputs = {"value": str}

    def run(self, ctx):
        """Ask."""
        return Result(0, outputs={"value": ctx.drivers.model.refuse()})

    def on_failure(self, ctx, error):
        """The safe value."""
        return Result.fallback({"value": "none"}, "the model refused")


@then("break")
def break_(ctx):
    """Fail."""
    return Result.fail("it broke")
'''
FLOW = """FLOW: F
  RUN [Side]
    AS [side]
  THEN ask for a refusal
  THEN fail once
  RUN [Every]
    AS [all]
  RUN [Plain]

  SCENARIO: Side
    THEN ask side

    IN PARALLEL

  SCENARIO: Plain
    THEN ask plain

  SCENARIO OUTLINE: Every
    THEN ask {x}
    PER [x] IN {input.items}
      IN PARALLEL {2}
"""


def project(root: Path, flow: str) -> Path:
    for folder in ("flows", "steps", "config/drivers"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "flows/f.skein").write_text(flow)
    (root / "steps/s.py").write_text(STEPS)
    (root / "drivers.py").write_text(DRIVERS)
    (root / "config/drivers/model.yaml").write_text("call_retry_max_wait_s: 0.01\n")
    (root / "skein.toml").write_text('[drivers.model]\nuse = "drivers:Model"\n')
    return root


def spans_of(run: Any) -> list[Span]:
    assert run.dir is not None, run.explain()
    return read_spans(DirectoryStore(run.dir))


@pytest.fixture
def run(tmp_path: Path) -> Any:
    done = Skein(project(tmp_path, FLOW)).run(tmp_path / "flows/f.skein", {"items": ["a", "b"]})
    assert done.status == "passed", done.explain()
    return done


def tree(spans: list[Span]) -> dict[str, list[str]]:
    """For each span the names from the run down to it."""
    by_id = {span.span_id: span for span in spans}

    def names(span: Span) -> list[str]:
        above = names(by_id[span.parent_span_id]) if span.parent_span_id else []
        return [*above, f"{span.kind} {span.name}"]

    return {span.span_id: names(span) for span in spans}


def test_the_tree_of_the_design(run: Any) -> None:
    spans = spans_of(run)
    found = sorted(" > ".join(names[1:]) for names in tree(spans).values() if len(names) > 1)
    ask = ["attempt run 1", "call model.ask", "retry try 2"]
    refused = ["line Refused", "attempt run 1", "call model.refuse"]

    def under(*start: str, rest: list[str]) -> list[str]:
        return [" > ".join([*start, *rest[:n]]) for n in range(len(rest) + 1)]

    wanted = [
        *under("branch root", rest=[]),
        *under("branch root", "line RUN Side", rest=[])[:0],
        *under("branch root", rest=refused)[1:],
        "branch root > line Refused > attempt on_failure 1",
        "branch root > line fail_once",
        "branch root > line fail_once > attempt run 1",
        "branch root > line fail_once > attempt run 2",
        "branch root > line RUN Every",
        "branch root > line RUN Plain",
        *under("branch root", "line ask", rest=ask),
        *under("branch root", "branch Side", rest=[]),
        "branch root > branch Side > line RUN Side",
        *under("branch root", "branch Side", "line ask", rest=ask),
        *under("branch root", "branch Every 1", rest=["line ask", *ask]),
        *under("branch root", "branch Every 2", rest=["line ask", *ask]),
    ]
    assert found == sorted(wanted)
    assert [span.name for span in spans if span.parent_span_id is None] == ["f"]
    assert {span.kind for span in spans} == set(SPAN_KINDS)


def test_the_ids_are_those_of_the_records(run: Any) -> None:
    data = json.loads((run.dir / "run.json").read_text())
    spans = spans_of(run)
    ids = {span.span_id for span in spans}
    assert len(ids) == len(spans)
    assert {span.trace_id for span in spans} == {data["trace_id"]}
    assert branch_span(data["trace_id"], "root") in ids
    records = [
        json.loads(line)
        for path in run.dir.rglob("calls.jsonl")
        if "steps" in path.parts
        for line in path.read_text().splitlines()
    ]
    assert len(records) == 5
    for record in records:
        assert {record["span_id"], record["parent_span_id"]} <= ids


def test_the_times_and_the_status(run: Any) -> None:
    spans = spans_of(run)
    by_id = {span.span_id: span for span in spans}
    for span in spans:
        assert span.start <= span.end, span
        parent = by_id.get(span.parent_span_id or "")
        if parent is not None and span.kind not in ("call", "retry"):
            assert parent.start <= span.start and span.end <= parent.end, (parent, span)
    wrong = {(span.kind, span.name) for span in spans if span.status == "error"}
    assert wrong == {("attempt", "run 1"), ("call", "model.refuse")}
    assert {span.status for span in spans} == {"ok", "error"}


def test_the_attributes(run: Any) -> None:
    spans = {span.name: span for span in spans_of(run)}
    call = spans["model.ask"].attributes
    assert call["skein.binding"] == "model" and call["skein.capability"] == "ask"
    assert (call["skein.input_tokens"], call["skein.output_tokens"]) == (3, 5)
    assert call["skein.retries"] == 1
    assert set(call["skein.flags"]) == {"read_only", "idempotent"}
    assert call["skein.result_bytes"] > 0
    assert spans["model.refuse"].attributes["skein.error_kind"] == "invalid_request"
    refused = spans["Refused"].attributes
    assert (refused["skein.state"], refused["skein.line"]) == ("fallback", 4)
    assert spans["Every 2"].attributes["skein.pass"] == 2
    assert spans["f"].attributes["skein.run_id"] == run.id
    assert spans["try 2"].attributes["skein.try"] == 2
    json.dumps([span.attributes for span in spans.values()], allow_nan=False)


def test_a_failed_run_ends_every_span(tmp_path: Path) -> None:
    flow = "FLOW: F\n  RUN [Inner]\n\n  SCENARIO: Inner\n    THEN break\n"
    done = Skein(project(tmp_path, flow)).run(tmp_path / "flows/f.skein")
    assert done.status == "failed"
    spans = spans_of(done)
    assert [(s.kind, s.name) for s in spans] == [
        ("attempt", "run 1"),
        ("line", "break_"),
        ("line", "RUN Inner"),
        ("branch", "root"),
        ("run", "f"),
    ]
    assert {span.status for span in spans} == {"error"}


def otherwise_spans(tmp_path: Path, how: str) -> tuple[Any, dict[str, Span]]:
    root = otherwise_project(tmp_path)
    file = root / "flows/f.skein"
    file.parent.mkdir(exist_ok=True)
    line = "  WHEN the model answers bad\n    AS [answer]\n"
    file.write_text(f"FLOW: F\n{line}    OTHERWISE {how}\n")
    done = Skein(root).run(file)
    return done, {span.name: span for span in spans_of(done) if span.kind != "attempt"}


def test_a_line_and_what_was_done_instead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    done, spans = otherwise_spans(tmp_path, "help is put into the box")
    line, instead, call = spans["answers"], spans["put_into"], spans["box.put"]
    assert done.status == "passed" and {s.status for s in spans.values()} == {"ok"}
    assert line.attributes["skein.state"] == "otherwise"
    assert line.attributes["skein.otherwise"] == "put_into"
    assert line.attributes["skein.failure_reason"] == "failed"
    assert line.attributes["skein.failure_message"] == "bad answer"
    assert line.attributes["skein.tries"] == 1 and "skein.reason" not in line.attributes
    assert instead.kind == "line" and instead.parent_span_id == line.span_id
    assert instead.attributes["skein.text"] == "OTHERWISE help is put into the box"
    assert (
        instead.attributes["skein.execution"] == 2 and "skein.otherwise" not in instead.attributes
    )
    assert line.start <= instead.start and instead.end <= line.end
    assert call.attributes["skein.otherwise"] == "put_into"
    assert call.attributes["skein.failure_reason"] == "failed"
    (file,) = done.dir.glob("steps/*/*/calls.jsonl")
    assert json.loads(file.read_text())["parent_span_id"] == instead.span_id
    attempts = [span for span in spans_of(done) if span.kind == "attempt"]
    assert [span.parent_span_id for span in attempts] == [line.span_id, instead.span_id]


@pytest.mark.parametrize(
    ("how", "states"),
    [
        ("nothing is taken instead", ("skipped", "skipped")),
        ("bad is taken instead", ("failed", "failed")),
        ("odd is taken instead", ("failed", "failed")),
    ],
)
def test_the_state_of_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str, states: tuple[str, str]
) -> None:
    monkeypatch.chdir(tmp_path)
    _, spans = otherwise_spans(tmp_path, how)
    line, instead = spans["answers"], spans["instead"]
    assert (line.attributes["skein.state"], instead.attributes["skein.state"]) == states
    wrong = states[0] == "failed"
    assert (line.status, instead.status) == (("error",) * 2 if wrong else ("ok",) * 2)
    assert line.attributes["skein.failure_reason"] == "failed"
    assert line.attributes.get("skein.reason") == ("failed" if wrong else None)


def test_a_secret_is_masked(run: Any) -> None:
    def mask(text: str) -> str:
        return text.replace("refused", "***")

    text = json.dumps([s.attributes for s in read_spans(DirectoryStore(run.dir), mask)])
    assert "refused" not in text and "***" in text


def test_spans_that_were_sent_are_not_made_again(run: Any) -> None:
    store = DirectoryStore(run.dir)
    records = [json.loads(line) for line in (run.dir / "journal.jsonl").read_text().splitlines()]
    everything = read_spans(store)
    cut = records[len(records) // 2]["seq"]
    traced = TracedRun.of(store)
    first = SpanReader(traced, store.read_bytes)
    begin = [span for record in records if record["seq"] <= cut for span in first.feed(record)]
    # The exporter of a resumed run reads the journal from its start.
    again = SpanReader(traced, store.read_bytes, after=cut)
    rest = [span for record in records for span in again.feed(record)]
    assert begin and rest and begin + rest == everything
