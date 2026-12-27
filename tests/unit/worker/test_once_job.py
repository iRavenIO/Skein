"""What the worker does with a job that has ONCE (docs/20 · `ONCE`)."""

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from skein.model.job import StepJob
from skein.model.result import Result
from skein.storage import once
from skein.storage.store import DirectoryStore
from skein.worker.once import applies, run_once, with_key
from tests.unit.worker.test_cache import job, store

KEY = ["p", "f", "line", "v"]
HASH = once.key_hash(KEY)


def once_job(run: str = "run-1", attempt: int = 1, execution: int = 1, **more: Any) -> StepJob:
    options = {"once": {"key": KEY, "hash": HASH}}
    return job(
        run_id=run,
        attempt=attempt,
        execution=execution,
        job_id=f"{run}/{execution}/run/{attempt}",
        **{"options": options, **more},
    )


class Worker:
    """Runs jobs on one run store and counts how often the step itself ran."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path, self.ran, self.warned = tmp_path, 0, list[str]()
        self.root = tmp_path / "runs/once"

    def __call__(self, given: StepJob, result: Result | None = None) -> Result:
        def step(_: StepJob) -> Result:
            self.ran += 1
            during = once.read_record(self.root, HASH)
            assert during is not None and during.state == "started"
            return result or Result(0, outputs={"n": self.ran}, metrics={"cost": 1.0})

        place = store(self.tmp_path, given.run_id)
        return run_once(given, self.tmp_path, place, lambda text: text, step, self.warned.append)

    def state(self) -> str | None:
        found = once.read_record(self.root, HASH)
        return found.state if found is not None else None


@pytest.fixture
def worker(tmp_path: Path) -> Worker:
    return Worker(tmp_path)


def test_done_before_does_not_run_the_step(worker: Worker) -> None:
    assert worker(once_job()).outputs == {"n": 1}
    assert worker.state() == "done"
    again = worker(once_job("run-2"))
    assert worker.ran == 1
    assert (again.code, again.outputs, again.once, again.metrics) == (0, {"n": 1}, True, {})


def test_started_by_the_same_job_goes_on(worker: Worker) -> None:
    given = once_job()
    record = once.OnceRecord(tuple(KEY), "started", "run-1", 1, job=given.job_id, hash=HASH)
    once.start(worker.root, record)
    result = worker(given)
    assert worker.ran == 1 and result.code == 0 and not result.once
    assert worker.state() == "done"


@pytest.mark.parametrize(
    "other",
    [once_job("run-2"), once_job(attempt=2), once_job(execution=7)],
    ids=["another run", "another attempt", "another pass of the run"],
)
def test_started_by_another_job_is_interrupted(worker: Worker, other: StepJob) -> None:
    first = once_job()
    once.start(
        worker.root,
        once.OnceRecord(tuple(KEY), "started", "run-1", 1, job=first.job_id, hash=HASH),
    )
    result = worker(other)
    assert worker.ran == 0 and worker.state() == "started"
    assert (result.code, result.reason, result.retryable) == (1, "interrupted", False)
    message = result.message or ""
    assert "p / f / line / v" in message and f"skein once forget {HASH[:12]}" in message


@pytest.mark.parametrize("lost", [False, True])
def test_the_message_says_whether_the_other_run_may_still_work(worker: Worker, lost: bool) -> None:
    """Who forgets the record of a job that works does the thing twice."""
    record = once.OnceRecord(tuple(KEY), "started", "run-1", 1, job="run-1/1/run/1", hash=HASH)
    once.start(worker.root, record)
    if lost:
        once.lose(worker.root, record)
    result = worker(once_job("run-2"))
    message, short = result.message or "", HASH[:12]
    assert worker.ran == 0 and result.lost == lost
    assert ("it is not known whether it happened" in message) == lost
    assert ("may still work on it; when that run is gone" in message) != lost
    assert (f"skein once done {short} or skein once forget {short}" in message) != lost


@pytest.mark.parametrize("failed", [Result.fail("no"), Result(1, reason="timeout")])
def test_a_failure_of_the_step_removes_the_record(worker: Worker, failed: Result) -> None:
    assert worker(once_job(), failed) is failed
    assert worker.state() is None
    assert worker(once_job("run-2")).code == 0 and worker.ran == 2


@pytest.mark.parametrize(
    ("safe", "unknown", "kept"),
    [(False, True, True), (None, True, True), (True, True, False), (False, False, False)],
    ids=["not safe", "a job of 0.8.0 does not say", "safe", "known"],
)
def test_a_failure_whose_outcome_is_not_known(
    worker: Worker, safe: bool | None, unknown: bool, kept: bool
) -> None:
    given = once_job()
    if safe is not None:
        given.options["once"]["safe"] = safe
    failed = Result(
        1, reason="timeout", message="no answer", metrics={"cost": 1.0}, driver_error=True
    )
    place = store(worker.tmp_path, given.run_id)
    result = run_once(
        given,
        worker.tmp_path,
        place,
        lambda text: text,
        lambda _: failed,
        worker.warned.append,
        lambda: unknown,
    )
    if not kept:
        assert result is failed and worker.state() is None
        return
    assert worker.state() == "started"
    assert (result.reason, result.retryable, result.driver_error) == ("interrupted", False, False)
    assert result.metrics == {"cost": 1.0}
    message = result.message or ""
    assert message.startswith("no answer (timeout)") and "p / f / line / v" in message
    assert f"skein once forget {HASH[:12]}" in message


def test_a_declared_code_is_done_too(worker: Worker) -> None:
    assert worker(once_job(), Result(3, outputs={"n": 3})).code == 3
    assert worker(once_job("run-2")).outputs == {"n": 3} and worker.ran == 1


def test_a_record_that_cannot_be_written_after_the_step_is_not_forgotten(worker: Worker) -> None:
    lost = Result(0, outputs={"file": {"$file": "absent.txt", "root": "run"}})
    assert worker(once_job(), lost) is lost
    assert worker.state() == "started" and "could not be written" in worker.warned[0]


def test_a_broken_record_fails_the_job(worker: Worker) -> None:
    worker(once_job())
    (worker.root / f"{HASH}.json").write_text("{")
    result = worker(once_job("run-2"))
    assert worker.ran == 1 and (result.code, result.retryable) == (1, False)


def test_which_jobs_ask_the_record() -> None:
    assert applies(once_job())
    assert not applies(job())
    assert not applies(once_job(phase="on_failure"))
    assert not applies(once_job(dry_run=True))


def test_the_worker_reads_a_file_by_its_content(tmp_path: Path) -> None:
    place = DirectoryStore(tmp_path / "runs/run-1")
    for name, text in (("a", "x"), ("b", "x"), ("c", "y")):
        (tmp_path / name).write_text(text)

    def hash_of(name: str) -> str:
        value = {"$file": name, "root": "project"}
        options = {"once": {"key": [*KEY[:3], None], "value": value}}
        found = with_key(dataclasses.replace(once_job(), options=options), tmp_path, place)
        given = found.options["once"]
        assert "value" not in given and given["hash"] == once.key_hash(given["key"])
        return str(given["hash"])

    assert hash_of("a") == hash_of("b") != hash_of("c")
