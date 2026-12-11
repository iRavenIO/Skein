from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from skein import Skein
from skein.engine.runtime import EngineRuntime
from skein.model.context import RunContext
from skein.model.job import StepJob
from skein.model.protocols import Executor
from skein.model.result import Result
from skein.storage.layout import RunLayout
from skein.storage.store import DirectoryStore

STEPS = '''
from skein import Then


class Hooked(Then):
    """Work with hooks."""

    pattern = "hooked"
    outputs = {"value": int}

    def run(self, ctx):
        return None

    def on_failure(self, ctx, error):
        return None

    def cleanup(self, ctx):
        return None


class CleanOnly(Then):
    """Work with a cleanup hook only."""

    pattern = "clean only"

    def run(self, ctx):
        return None

    def cleanup(self, ctx):
        return None
'''


@dataclass
class Frame:
    ctx: RunContext
    scenario: str = "Main"
    frame_id: str = "root"
    activation: str = "root"


class PhaseExecutor:
    name = "local"
    offers: set[str] = set()

    def __init__(self, results: dict[str, list[Result]]) -> None:
        self.results = results
        self.jobs: list[StepJob] = []

    def prepare(self, run: Any) -> None:
        pass

    def submit(self, job: StepJob) -> Any:
        self.jobs.append(job)
        return SimpleNamespace(job_id=job.job_id, locator=None, phase=job.phase)

    def wait(self, handle: Any) -> Result:
        return self.results[handle.phase].pop(0)


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/hooked.py").write_text(STEPS)
    return Skein(tmp_path)


def execute(
    project: Skein, text: str, results: dict[str, list[Result]]
) -> tuple[Any, list[str], PhaseExecutor, EngineRuntime]:
    feature = Path(project.root) / "test.feature"
    feature.write_text("FEATURE: Test\n  SCENARIO: Main\n" + text)
    planned = project.plan(feature, {})
    assert not planned.problems
    assert planned.plan is not None
    store = DirectoryStore(Path(project.root) / "runs/run-1")
    executor = PhaseExecutor(results)
    executors = cast(Mapping[str, Executor], {"local": executor})
    rt = EngineRuntime(planned.plan, project.registry, RunLayout("run-1", store), executors)
    order: list[str] = []
    append = rt.journal.append

    def journal(type: str, **data: Any) -> None:
        append(type, **data)
        phase = data.get("phase") or data.get("job_id", "").rsplit("/", 2)[-2:-1]
        order.append(f"{type}:{phase if isinstance(phase, str) else ''.join(phase)}".rstrip(":"))

    def emit(event: str, **data: Any) -> bool:
        order.append(event)
        return True

    rt.journal.append = journal  # type: ignore[method-assign]
    rt.emit = emit  # type: ignore[method-assign]
    line = rt.plan.lines[0]
    outcome = rt.kind(line).execute(line, Frame(RunContext("run-1")), rt)
    return outcome, order, executor, rt


def test_success_runs_cleanup_then_commits_then_step_after(project: Skein) -> None:
    outcome, order, executor, _ = execute(
        project,
        "    THEN hooked\n",
        {"run": [Result(0, outputs={"value": 1})], "cleanup": [Result(0)]},
    )
    assert outcome.is_ok
    assert order == [
        "step.before",
        "line.started",
        "attempt.started:run",
        "attempt.finished:run",
        "attempt.started:cleanup",
        "hook.finished:cleanup",
        "commit",
        "step.after",
    ]
    assert executor.jobs[1].job_id == "run-1/1/cleanup/1"
    assert executor.jobs[1].options["logdir"] == "steps/0001-hooked/cleanup"
    assert executor.jobs[1].timeout_s == 60


def test_failure_runs_on_failure_then_cleanup_then_events(project: Skein) -> None:
    outcome, order, executor, _ = execute(
        project,
        "    THEN hooked\n",
        {"run": [Result.fail("no")], "on_failure": [Result(0)], "cleanup": [Result(0)]},
    )
    assert outcome.is_failed and outcome.failure.reason == "failed"
    assert order == [
        "step.before",
        "line.started",
        "attempt.started:run",
        "attempt.finished:run",
        "attempt.started:on_failure",
        "hook.finished:on_failure",
        "attempt.started:cleanup",
        "hook.finished:cleanup",
        "step.failed",
        "step.after",
    ]
    assert executor.jobs[1].error == {"reason": "failed", "message": "no", "code": 1, "attempt": 1}
    assert executor.jobs[1].options["logdir"] == "steps/0001-hooked/on_failure"


def test_hooks_run_once_after_the_last_timed_out_attempt(project: Skein) -> None:
    timeout = Result(1, reason="timeout", message="killed after 60s")
    outcome, _, executor, _ = execute(
        project,
        "    THEN hooked\n",
        {"run": [timeout] * 3, "on_failure": [Result(0)], "cleanup": [Result(0)]},
    )
    assert outcome.is_failed and outcome.failure.reason == "timeout"
    assert [job.phase for job in executor.jobs] == ["run"] * 3 + ["on_failure", "cleanup"]
    assert executor.jobs[3].error is not None
    assert executor.jobs[3].error["reason"] == "timeout"
    assert executor.jobs[3].error["attempt"] == 3


def test_a_failing_hook_is_logged_and_changes_nothing(project: Skein) -> None:
    outcome, _, _, rt = execute(
        project,
        "    THEN hooked\n",
        {
            "run": [Result(0, outputs={"value": 1})],
            "cleanup": [Result(1, reason="error", message="cleanup broke")],
        },
    )
    assert outcome.is_ok
    finished = [r for r in rt.journal.read() if r["type"] == "hook.finished"]
    assert [(r["phase"], r["ok"]) for r in finished] == [("cleanup", False)]
    log = rt.store.read_bytes(rt.layout.core_log).decode()
    assert "cleanup hook of line 3 failed: error: cleanup broke" in log


def test_only_defined_hooks_run(project: Skein) -> None:
    outcome, _, executor, _ = execute(
        project, "    THEN clean only\n", {"run": [Result.fail("no")], "cleanup": [Result(0)]}
    )
    assert outcome.is_failed
    assert [job.phase for job in executor.jobs] == ["run", "cleanup"]
