"""StepLog and step.jsonl (docs/17 · The log service)."""

import dataclasses
import json
import logging
import threading
from pathlib import Path
from typing import Any

import pytest

from skein import StepLog
from skein.env.masking import Masker
from skein.model.job import StepJob
from skein.storage.store import DirectoryStore
from skein.worker.log import JobLog

BASE_FIELDS = {
    "ts", "level", "message", "source", "event", "feature", "run_id", "scenario", "frame",
    "line", "keyword", "step", "step_id", "execution", "attempt", "phase", "driver",
    "record_id", "fields",
}  # fmt: skip
CONTEXT = {
    "feature": "ops/deploy",
    "scenario": "Main",
    "frame": "f1",
    "line": 7,
    "keyword": "Then",
    "step": "deploy",
}


def make_job(**changes: Any) -> StepJob:
    base = StepJob(
        job_id="run-1/2/run/3",
        run_id="run-1",
        execution=2,
        attempt=3,
        phase="run",
        step="pkg.mod:Deploy",
        step_hash="h",
        params={},
        inputs=[],
        error=None,
        drivers={},
        env={},
        secret_names=[],
        workdir="steps/0002-deploy/files",
        timeout_s=10,
        dry_run=False,
        options={"logdir": "steps/0002-deploy/attempt-3"},
        log_context=dict(CONTEXT),
    )
    return dataclasses.replace(base, **changes)


class Setup:
    def __init__(self, tmp_path: Path, secrets: tuple[str, ...] = (), **changes: Any) -> None:
        self.store = DirectoryStore(tmp_path / "run")
        self.job = make_job(**changes)
        self.logger = logging.Logger("test", level=logging.DEBUG)
        self.text: list[str] = []
        handler = logging.Handler()
        handler.emit = lambda record: self.text.append(handler.format(record))  # type: ignore[method-assign]
        self.logger.addHandler(handler)
        self.job_log = JobLog(self.job, self.store, self.logger, Masker(secrets).mask)
        self.log: StepLog = self.job_log.step_log()

    def records(self) -> list[dict[str, Any]]:
        path = "steps/0002-deploy/attempt-3/step.jsonl"
        if not self.store.exists(path):
            return []
        lines = self.store.read_bytes(path).decode().splitlines()
        return [json.loads(line) for line in lines]


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def test_every_record_has_every_base_field(setup: Setup) -> None:
    setup.log.info("hello")
    [record] = setup.records()
    assert set(record) == BASE_FIELDS
    assert record["level"] == "info" and record["message"] == "hello"
    assert record["source"] == "step" and record["event"] is None and record["driver"] is None
    assert record["feature"] == "ops/deploy" and record["scenario"] == "Main"
    assert record["frame"] == "f1" and record["line"] == 7 and record["keyword"] == "Then"
    assert record["step"] == "deploy" and record["step_id"] == "pkg.mod:Deploy"
    assert (record["execution"], record["attempt"], record["phase"]) == (2, 3, "run")
    assert record["run_id"] == "run-1" and record["fields"] == {}
    assert record["ts"].endswith("Z") and "." in record["ts"]


def test_each_method_sets_its_level(setup: Setup) -> None:
    setup.job_log.threshold = "debug"
    setup.log.debug("d")
    setup.log.info("i")
    setup.log.warning("w")
    setup.log.error("e")
    try:
        raise ValueError("boom")
    except ValueError:
        setup.log.exception("x")
    assert [r["level"] for r in setup.records()] == ["debug", "info", "warning", "error", "error"]


def test_the_threshold_filters_step_jsonl_but_not_step_log(tmp_path: Path) -> None:
    setup = Setup(tmp_path)  # the default threshold is info
    setup.log.debug("quiet")
    setup.log.info("loud")
    assert [r["message"] for r in setup.records()] == ["loud"]
    assert any("quiet" in line for line in setup.text)  # step.log keeps its V1 behaviour


def test_the_level_comes_from_the_job_options(tmp_path: Path) -> None:
    options = {"logdir": "steps/0002-deploy/attempt-3", "log_level": "warning"}
    setup = Setup(tmp_path, options=options)
    setup.log.info("no")
    setup.log.warning("yes")
    assert [r["message"] for r in setup.records()] == ["yes"]


def test_percent_arguments_and_fields(setup: Setup) -> None:
    setup.log.info("scored %s of %d", "a", 3, checks=3, model="gpt")
    [record] = setup.records()
    assert record["message"] == "scored a of 3"
    assert record["fields"] == {"checks": 3, "model": "gpt"}
    assert setup.text == ["scored a of 3"]


def test_a_single_mapping_gives_the_names(setup: Setup) -> None:
    setup.log.info("%(a)s of %(b)d", {"a": "x", "b": 2})
    setup.log.info("%(c)s", {"a": 1})
    first, second = setup.records()
    assert first["message"] == "x of 2"
    assert second["message"] == "%(c)s ({'a': 1},)"


def test_record_ids_count_from_one_for_the_whole_job(setup: Setup) -> None:
    driver = setup.job_log.driver_log("files")
    setup.log.info("a")
    driver.info("b")
    setup.log.info("c")
    ids = [r["record_id"] for r in setup.records()]
    assert ids == [f"run-1/2/run/3/{n}" for n in (1, 2, 3)]


def test_driver_records_name_the_binding(setup: Setup) -> None:
    setup.job_log.driver_log("files").info("read", rows=2)
    [record] = setup.records()
    assert record["source"] == "driver" and record["driver"] == "files"
    assert record["fields"] == {"rows": 2}
    assert setup.text == ["[files] read"]


def test_bind_nests_and_children_win(setup: Setup) -> None:
    child = setup.log.bind(ticket=5, kind="a").bind(kind="b")
    child.info("x", extra=1)
    setup.log.info("y")
    first, second = setup.records()
    assert first["fields"] == {"ticket": 5, "kind": "b", "extra": 1}
    assert second["fields"] == {}


def test_a_field_that_is_not_json_becomes_its_repr(setup: Setup) -> None:
    setup.log.info("x", path=Path("/a"), items={1, 2}, nested={"p": Path("/b")}, bad=float("nan"))
    [record] = setup.records()
    fields = record["fields"]
    assert fields["path"] == repr(Path("/a")) and fields["items"] == repr({1, 2})
    assert fields["nested"] == {"p": repr(Path("/b"))} and fields["bad"] == repr(float("nan"))


def test_a_field_named_message_stays_under_fields(setup: Setup) -> None:
    setup.log.info("text", message="other", level="debug")
    [record] = setup.records()
    assert record["message"] == "text" and record["level"] == "info"
    assert record["fields"] == {"message": "other", "level": "debug"}


def test_a_secret_is_masked_in_message_key_and_value(tmp_path: Path) -> None:
    setup = Setup(tmp_path, secrets=("s3cr3t-value",))
    fields = {"k-s3cr3t-value": "v-s3cr3t-value", "n": ["s3cr3t-value"]}
    setup.log.info("token s3cr3t-value", **fields)
    [record] = setup.records()
    text = json.dumps(record)
    assert "s3cr3t-value" not in text
    assert record["message"] == "token ***"
    assert record["fields"] == {"k-***": "v-***", "n": ["***"]}


def test_exception_includes_the_traceback(setup: Setup) -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        setup.log.exception("failed %s", "here", step_no=2)
    [record] = setup.records()
    assert record["level"] == "error" and record["message"] == "failed here"
    assert "ValueError: boom" in record["fields"]["traceback"]
    assert record["fields"]["step_no"] == 2


def test_a_bad_format_does_not_raise(setup: Setup) -> None:
    setup.log.info("100% sure %s")
    [record] = setup.records()
    assert record["message"].startswith("100% sure")


def test_step_log_is_a_logger_like_object_for_old_steps(setup: Setup) -> None:
    setup.log.info("text %s", 5)
    setup.log.warning("w")
    assert setup.text == ["text 5", "w"]


def test_record_ids_of_two_threads_differ(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    both = threading.Barrier(2)  # holds each record between its count and its id

    def late() -> str:
        both.wait(timeout=5)
        return "now"

    monkeypatch.setattr("skein.worker.log.timestamp", late)
    log = setup.log
    threads = [threading.Thread(target=log.info, args=("x",)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len({record["record_id"] for record in setup.records()}) == 2
