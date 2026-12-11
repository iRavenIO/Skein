"""Resume an interrupted run: one test per row of the table in docs/03 §7."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from skein_sample.drivers import Chat, GitLab, Model

from skein import Skein
from skein.executors.inline import InlineExecutor, InlineHandle
from skein.model.job import StepJob
from skein.model.serialize import from_json
from skein.sdk.fakes import fake
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock
from skein.storage.store import open_store
from tests.features.support import FIXTURES, copy_sample, feature

BODY = """  BACKGROUND:
    ON [failed]
      GO to [Report the failure]
  SCENARIO: Main
    THEN score the check tests
    THEN comment hello on 42
    RUN [Lint]

  SCENARIO: Lint
    THEN score the check lint
      AS [lint_score]

  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
"""


def drivers() -> dict[str, Any]:
    def answers(name: str) -> dict[str, Any]:
        loaded: dict[str, Any] = yaml.safe_load((FIXTURES / f"{name}.yaml").read_text())
        answers: dict[str, Any] = loaded["answers"]
        return answers

    return {
        "gitlab": fake(GitLab, answers=answers("gitlab")),
        "chat": fake(Chat, answers=answers("chat")),
        "model": fake(Model, answers=answers("model")),
    }


def calls(used: dict[str, Any], driver: str, name: str) -> list[dict[str, Any]]:
    return [params for called, params in used[driver].calls if called == name]


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    sample = copy_sample(tmp_path)
    feature(sample, BODY)
    return Skein(sample, runs=sample / ".runs")


@pytest.fixture
def finished(project: Skein) -> Any:
    run = project.run(
        Path(project.root) / "features/test.feature",
        executor="inline",
        driver_objects=drivers(),
    )
    assert run.status == "passed", run.explain()
    return run


def records(run: Any) -> list[dict[str, Any]]:
    return list(Journal(run.dir / "journal.jsonl").read())


def cut(run: Any, keep: int) -> list[dict[str, Any]]:
    """Keep the first `keep` records, as if the engine stopped after them. Jobs that
    started later never ran, so their folders go too."""
    every = records(run)
    kept = every[:keep]
    for record in every[keep:]:
        if record["type"] == "attempt.started":
            shutil.rmtree(run.dir / record["job"]["options"]["logdir"], ignore_errors=True)
    text = "".join(json.dumps(record) + "\n" for record in kept)
    (run.dir / "journal.jsonl").write_text(text)
    return kept


def index(run: Any, kind: str, job: str) -> int:
    """The position of the first `kind` record of a job whose id ends with `job`."""
    return next(
        i
        for i, record in enumerate(records(run))
        if record["type"] == kind and record.get("job_id", "").endswith(job)
    )


def started(run: Any, job: str) -> dict[str, Any]:
    return records(run)[index(run, "attempt.started", job)]


def forget_result(run: Any, job: str) -> None:
    (run.dir / started(run, job)["job"]["options"]["logdir"] / "result.json").unlink()


def metrics(run: Any) -> dict[str, float]:
    data: dict[str, float] = json.loads((run.dir / "run.json").read_text())["metrics"]
    return data


def after_cut(run: Any, keep: int) -> list[str]:
    return [record["type"] for record in records(run)[keep:]]


def test_after_a_commit_the_run_goes_on_with_the_next_line(project: Skein, finished: Any) -> None:
    totals = metrics(finished)
    keep = next(i for i, r in enumerate(records(finished)) if r["type"] == "commit") + 1
    cut(finished, keep)
    used = drivers()
    run = project.resume(finished.id, executor="inline", driver_objects=used)
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.id == finished.id and run.dir == finished.dir
    assert after_cut(run, keep)[0] == "run.resumed"
    assert calls(used, "model", "score") == [{"check": "lint"}]
    assert len(calls(used, "gitlab", "post_note")) == 1
    assert metrics(run) == totals


def test_an_attempt_with_a_result_is_finished_from_it(project: Skein, finished: Any) -> None:
    totals = metrics(finished)
    keep = index(finished, "attempt.finished", "/2/run/1")
    cut(finished, keep)
    used = drivers()
    run = project.resume(finished.id, executor="inline", driver_objects=used)
    assert run.status == "passed", run.explain()
    assert calls(used, "gitlab", "post_note") == []
    assert after_cut(run, keep)[:2] == ["run.resumed", "attempt.finished"]
    assert metrics(run) == totals


class Finding(InlineExecutor):
    """An executor that finds one job still running."""

    def __init__(self, driver_objects: dict[str, Any], job: dict[str, Any]) -> None:
        super().__init__(driver_objects)
        self.job = from_json(StepJob, job)
        self.found: list[str] = []

    def find(self, job_id: str) -> InlineHandle | None:
        self.found.append(job_id)
        return self.submit(self.job) if job_id == self.job.job_id else None


def test_an_attempt_still_running_is_waited_for(project: Skein, finished: Any) -> None:
    record = started(finished, "/2/run/1")
    forget_result(finished, "/2/run/1")
    cut(finished, index(finished, "attempt.finished", "/2/run/1"))
    used = drivers()
    executor = Finding(used, record["job"])
    run = project.resume(finished.id, executor=executor, driver_objects=used)
    assert run.status == "passed", run.explain()
    assert executor.found == [record["job_id"]]
    assert len(calls(used, "gitlab", "post_note")) == 1
    assert not list(finished.dir.glob("steps/0002-comment/attempt-1-r*"))


def test_an_interrupted_safe_attempt_runs_again(project: Skein, finished: Any) -> None:
    totals = metrics(finished)
    forget_result(finished, "/1/run/1")
    cut(finished, index(finished, "attempt.finished", "/1/run/1"))
    used = drivers()
    run = project.resume(finished.id, executor="inline", driver_objects=used)
    assert run.status == "passed", run.explain()
    assert calls(used, "model", "score") == [{"check": "tests"}, {"check": "lint"}]
    again = finished.dir / "steps/0001-score/attempt-1-r1"
    assert (again / "job.json").exists() and (again / "result.json").exists()
    assert run.executions[0]["attempts"][0]["attempt"] == 1
    assert metrics(run) == totals


def test_an_interrupted_attempt_that_is_not_safe_fails_its_line(
    project: Skein, finished: Any
) -> None:
    forget_result(finished, "/2/run/1")
    cut(finished, index(finished, "attempt.finished", "/2/run/1"))
    used = drivers()
    run = project.resume(finished.id, executor="inline", driver_objects=used)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "interrupted"
    assert calls(used, "gitlab", "post_note") == []
    assert "Report the failure" in run.path
    assert calls(used, "chat", "post") == [{"channel": "#platform-alerts", "text": "comment"}]
    assert calls(used, "model", "score") == []


def test_rerun_interrupted_runs_the_attempt_again(project: Skein, finished: Any) -> None:
    forget_result(finished, "/2/run/1")
    cut(finished, index(finished, "attempt.finished", "/2/run/1"))
    used = drivers()
    run = project.resume(
        finished.id, executor="inline", driver_objects=used, rerun_interrupted=True
    )
    assert run.status == "passed", run.explain()
    assert len(calls(used, "gitlab", "post_note")) == 1
    assert (finished.dir / "steps/0002-comment/attempt-1-r1/result.json").exists()


def test_a_hook_that_did_not_finish_runs_again(project: Skein, finished: Any) -> None:
    hook = index(finished, "attempt.started", "/2/cleanup/1")
    forget_result(finished, "/2/cleanup/1")
    cut(finished, hook + 1)
    used = drivers()
    run = project.resume(finished.id, executor="inline", driver_objects=used)
    assert run.status == "passed", run.explain()
    assert calls(used, "gitlab", "post_note") == []
    assert (finished.dir / "steps/0002-comment/cleanup-r1/result.json").exists()
    assert after_cut(run, hook + 1)[:2] == ["run.resumed", "attempt.started"]
    assert "hook.finished" in after_cut(run, hook + 1)


def test_a_called_frame_that_returned_finishes_its_caller_line(
    project: Skein, finished: Any
) -> None:
    keep = next(i for i, r in enumerate(records(finished)) if r["type"] == "return") + 1
    cut(finished, keep)
    used = drivers()
    run = project.resume(finished.id, executor="inline", driver_objects=used)
    assert run.status == "passed", run.explain()
    assert used["model"].calls == [] and used["gitlab"].calls == []
    assert after_cut(run, keep) == ["run.resumed", "run.finished"]


def test_a_finished_run_cannot_resume(project: Skein, finished: Any) -> None:
    run = project.resume(finished.id, executor="inline", driver_objects=drivers())
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert "finished" in run.problems[0].message


def test_a_run_locked_by_a_live_engine_cannot_resume(project: Skein, finished: Any) -> None:
    cut(finished, len(records(finished)) - 1)
    lock = RunLock(RunLayout(finished.id, open_store(f"file://{project.runs_dir()}", finished.id)))
    lock.acquire()
    try:
        run = project.resume(finished.id, executor="inline", driver_objects=drivers())
    finally:
        lock.release()
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert run.problems[0].code == "R002"


def test_an_empty_journal_is_an_invalid_run_not_an_exception(project: Skein, finished: Any) -> None:
    (finished.dir / "journal.jsonl").write_text("")
    run = project.resume(finished.id, executor="inline", driver_objects=drivers())
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert "journal.jsonl" in run.problems[0].message


def test_a_journal_that_does_not_start_with_run_started_is_invalid(
    project: Skein, finished: Any
) -> None:
    lines = [json.loads(line) for line in (finished.dir / "journal.jsonl").read_text().splitlines()]
    lines[0]["type"] = "line.started"
    (finished.dir / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in lines))
    run = project.resume(finished.id, executor="inline", driver_objects=drivers())
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert "journal.jsonl" in run.problems[0].message and "run.started" in run.problems[0].message


def test_resume_takes_the_lock_before_it_reads_the_run(project: Skein, finished: Any) -> None:
    (finished.dir / "run.json").write_text("{half written")
    lock = RunLock(RunLayout(finished.id, open_store(f"file://{project.runs_dir()}", finished.id)))
    lock.acquire()
    try:
        run = project.resume(finished.id, executor="inline", driver_objects=drivers())
    finally:
        lock.release()
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert run.problems[0].code == "R002"


def test_the_journal_says_finished_before_run_json_does(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skein.engine import controller

    seen: list[tuple[str, str]] = []
    original = controller.write_run_json

    def spy(rt: Any, state: Any, status: str, exit_status: int | None) -> None:
        last = list(Journal(rt.layout.journal, rt.store).read())[-1]["type"]
        seen.append((status, last))
        original(rt, state, status, exit_status)

    monkeypatch.setattr(controller, "write_run_json", spy)
    run = project.run(
        Path(project.root) / "features/test.feature",
        executor="inline",
        driver_objects=drivers(),
    )
    assert run.status == "passed", run.explain()
    assert seen[0] == ("running", "run.started")
    assert seen[-1] == ("passed", "run.finished")


def test_a_run_whose_run_json_was_not_written_after_run_finished_is_completed_by_resume(
    project: Skein, finished: Any
) -> None:
    final = json.loads((finished.dir / "run.json").read_text())
    stale = {**final, "status": "running", "exit_status": None, "metrics": {}, "path": ["Main"]}
    (finished.dir / "run.json").write_text(json.dumps(stale))
    before = (finished.dir / "journal.jsonl").read_text()
    run = project.resume(finished.id, executor="inline", driver_objects=drivers())
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    repaired = json.loads((finished.dir / "run.json").read_text())
    assert repaired["status"] == "passed" and repaired["exit_status"] == 0
    assert repaired["metrics"] == final["metrics"] and repaired["path"] == final["path"]
    assert (finished.dir / "journal.jsonl").read_text() == before
    assert [r["id"] for r in project.list_runs(status="running")] == []
