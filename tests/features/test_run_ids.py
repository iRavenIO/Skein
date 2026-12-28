"""Two runs that draw the same id, and a step under `OTHERWISE` that never runs."""

import sys
from pathlib import Path

import pytest

from skein.executors.local import LocalExecutor
from skein.model.job import StepJob
from tests.support.otherwise import calls, flow, otherwise_project
from tests.support.v021 import skein, write

LINE = "WAIT until never is over"


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    otherwise_project(tmp_path)
    return write(tmp_path, flow(LINE, "bad is taken instead"))


def test_a_run_that_draws_the_id_of_another_takes_the_next_one(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn = iter(["20260101-000000-aaaa"] * 2 + ["20260101-000000-bbbb"])
    monkeypatch.setattr("skein.api.stores.new_run_id", lambda: next(drawn))
    root = path.parent.parent
    first = skein(root).run(path)
    second = skein(root).run(path)
    assert (first.id, second.id) == ("20260101-000000-aaaa", "20260101-000000-bbbb")
    # Under one id, the second run takes the result of the first for its own step.
    assert [call.split()[0] for call in calls(root)].count("instead") == 2, second.explain()


def test_a_rerun_does_not_take_the_id_of_the_run_it_copies(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn = iter(["20260101-000000-aaaa"] * 2 + ["20260101-000000-bbbb"])
    monkeypatch.setattr("skein.api.stores.new_run_id", lambda: next(drawn))
    root = path.parent.parent
    first = skein(root).run(path)
    again = skein(root).rerun(str(first.id), "2")
    assert again.id == "20260101-000000-bbbb", again.explain()


def test_explain_names_a_step_under_otherwise_whose_worker_never_ran_it(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = LocalExecutor.worker_command

    def broken(self: LocalExecutor, job: StepJob, url: str, python: str) -> list[str]:
        if job.failure is not None:  # the job of the step under OTHERWISE
            return [sys.executable, "-c", "raise SystemExit(3)"]
        return command(self, job, url, python)

    monkeypatch.setattr(LocalExecutor, "worker_command", broken)
    root = path.parent.parent
    run = skein(root).run(path)
    assert (run.status, len(calls(root))) == ("failed", 1)
    said = "failed: crashed: the worker ended with exit status 3 and wrote no result"
    assert said in run.explain()
    assert said.removeprefix("failed: ") in skein(root).show(str(run.id), "2").text()


def test_explain_says_at_which_level_each_otherwise_failed(path: Path) -> None:
    root = path.parent.parent
    levels = write(
        root,
        "  RUN [Reply]\n    OTHERWISE bad is taken instead\n"
        "  SCENARIO: Reply\n    WHEN the model answers bad\n"
        "      OTHERWISE bad is taken instead\n"
        "    OTHERWISE bad is taken instead\n",
    )
    run = skein(root).run(levels)
    said = [line.split(":")[0] for line in run.explain().splitlines() if "otherwise of" in line]
    assert said == [
        "otherwise of the line, after line 5",
        "otherwise of the scenario, after line 5",
        "otherwise of the RUN line, after line 2",
    ], run.explain()
