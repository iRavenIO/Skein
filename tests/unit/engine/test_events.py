import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.engine.runtime import EngineRuntime
from skein.storage.journal import Journal

STEPS = '''from skein import Result, then, watch


@then("spend {n:int} tokens")
def spend(ctx, n):
    """Spend tokens."""
    ctx.metrics.add("tokens", n)


@then("spend {n:int} tokens and fail")
def spend_and_fail(ctx, n):
    """Spend tokens, then fail."""
    return Result(1, reason="failed", message="no", metrics={"tokens": n})


@then("work", outputs={"done": bool})
def work(ctx):
    """Work."""
    return Result(0, outputs={"done": True})


@then("recover")
def recover(ctx):
    """Recover."""


@watch("the first gate", events=["step.before"], blocking=True)
def first_gate(ctx, event):
    """Allow everything."""
    return Result(0)


@watch("the budget of {limit:int}", events=["step.before"], blocking=True)
def budget(ctx, event, limit):
    """Stop when the tokens are used up."""
    used = ctx.run.metrics.get("tokens", 0)
    if used >= limit:
        return Result.fail(f"{used:g} of {limit} tokens used")
    return Result(0)


@watch("a broken gate", events=["step.before"], blocking=True)
def broken_gate(ctx, event):
    """Always raise."""
    raise RuntimeError("gate broke")


@watch("the steps after they end", events=["step.after"])
def observer(ctx, event):
    """Observe and fail; it must not matter."""
    raise RuntimeError(f"observer saw {event['step']}")


@watch("only wait lines", events=["step.before"], blocking=True, only=["Wait"])
def only_wait(ctx, event):
    """Veto everything it sees."""
    return Result.fail("vetoed a wait line")


@watch("the run ends slowly", events=["run.finished"], timeout="1s")
def slow(ctx, event):
    """Hang past the timeout."""
    import time

    time.sleep(1.5)
'''


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Skein:
    monkeypatch.setattr(EngineRuntime, "sleep", lambda self, seconds: None)
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/watching.py").write_text(STEPS)
    return Skein(tmp_path)


def run(project: Skein, background: str, body: str) -> Any:
    path = Path(project.root) / "test.feature"
    path.write_text("FEATURE: Test\n  BACKGROUND:\n" + background + "\n  SCENARIO: Main\n" + body)
    planned = project.plan(path)
    assert not planned.problems, planned.problems
    return project.run(path, executor="inline")


def watcher_jobs(run_dir: Path) -> list[str]:
    return [
        record["job"]["step"].rsplit(":", 1)[1]
        for record in Journal(run_dir / "journal.jsonl").read()
        if record["type"] == "attempt.started"
        and record["locator"] is None
        and record["job"]["step"].rsplit(":", 1)[1]
        in {"first_gate", "budget", "broken_gate", "observer", "only_wait", "slow"}
    ]


def test_gates_run_in_background_order_and_a_veto_fails_the_line(project: Skein) -> None:
    result = run(
        project,
        "    WATCH the first gate\n    WATCH the budget of 5\n",
        "    THEN spend 5 tokens\n    THEN work\n",
    )
    assert (result.status, result.exit_status) == ("failed", 1)
    assert result.failure.reason == "vetoed"
    assert result.failure.message == "budget: 5 of 5 tokens used"
    assert result.failure.step == "work"
    assert watcher_jobs(result.dir) == ["first_gate", "budget", "first_gate", "budget"]
    # The vetoed step never ran: one line execution, no hooks.
    assert [e["line"] for e in result.executions] == [7]
    with pytest.raises(KeyError):
        result.outputs("work")


def test_a_gate_sees_metrics_of_failed_attempts(project: Skein) -> None:
    result = run(
        project,
        "    WATCH the budget of 3\n",
        "    THEN spend 3 tokens and fail\n      ON [failed]\n        GO to [Recovery]\n"
        "\n  SCENARIO: Recovery\n    THEN recover\n",
    )
    assert result.status == "failed"
    assert result.failure.reason == "vetoed"
    assert result.failure.step == "recover"
    data = json.loads((result.dir / "run.json").read_text())
    assert data["metrics"] == {"tokens": 3}


def test_a_gate_that_keeps_failing_vetoes_after_its_attempts(project: Skein) -> None:
    result = run(project, "    WATCH a broken gate\n", "    THEN work\n")
    assert result.failure.reason == "vetoed"
    assert "gate broke" in result.failure.message
    assert watcher_jobs(result.dir) == ["broken_gate"] * 3
    assert result.executions == []


def test_async_watchers_never_change_the_run(project: Skein) -> None:
    result = run(project, "    WATCH the steps after they end\n", "    THEN work\n")
    assert (result.status, result.exit_status) == ("passed", 0)
    assert set(result.context.outputs) == {"work"}
    assert watcher_jobs(result.dir) == ["observer"]
    log = (result.dir / "skein.log").read_text()
    assert "async watcher observer on step.after failed: error: observer saw work" in log
    finished = [
        r for r in Journal(result.dir / "journal.jsonl").read() if r["type"] == "attempt.finished"
    ]
    assert len(finished) == 2


def test_an_async_watcher_past_its_timeout_is_killed_and_logged(project: Skein) -> None:
    result = run(project, "    WATCH the run ends slowly\n", "    THEN work\n")
    assert result.status == "passed"
    log = (result.dir / "skein.log").read_text()
    assert "async watcher slow on run.finished was killed after 1 s" in log


def test_only_limits_a_watcher_to_its_keywords(project: Skein) -> None:
    result = run(project, "    WATCH only wait lines\n", "    THEN work\n")
    assert result.status == "passed"
    assert watcher_jobs(result.dir) == []


def test_watcher_jobs_get_the_event_and_a_frozen_view(project: Skein) -> None:
    result = run(
        project,
        "    WATCH the first gate\n",
        "    THEN spend 2 tokens\n    THEN work\n",
    )
    assert result.status == "passed"
    jobs = [
        r["job"]
        for r in Journal(result.dir / "journal.jsonl").read()
        if r["type"] == "attempt.started" and r["job"]["step"].endswith(":first_gate")
    ]
    assert [job["params"]["event"]["name"] for job in jobs] == ["step.before"] * 2
    assert jobs[1]["params"]["event"]["step"] == "work"
    view = json.loads((result.dir / jobs[1]["run_view"]).read_text())
    assert view["metrics"] == {"tokens": 2}
    assert view["outputs"] == {"spend": {}}


def commits(result: Any) -> list[str | None]:
    return [
        r["reference"]
        for r in Journal(result.dir / "journal.jsonl").read()
        if r["type"] == "commit"
    ]


def test_an_async_watcher_that_cannot_be_submitted_does_not_fail_the_line(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(self: Any, job: Any) -> None:
        raise RuntimeError("executor down")

    monkeypatch.setattr("skein.engine.events.Bus.submit", down)
    result = run(project, "    WATCH the steps after they end\n", "    THEN work\n")
    assert (result.status, result.exit_status) == ("passed", 0), result.explain()
    assert commits(result) == ["work"]
    assert "executor down" in (result.dir / "skein.log").read_text()
    failed = [
        r for r in Journal(result.dir / "journal.jsonl").read() if r["type"] == "watcher.failed"
    ]
    assert len(failed) == 1 and "executor down" in failed[0]["message"]


def test_an_async_watcher_that_cannot_be_built_does_not_fail_the_line(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = EngineRuntime.build_job

    def build(self: EngineRuntime, line: Any, *args: Any, **kwargs: Any) -> Any:
        if line.line.keyword == "WATCH":
            raise RuntimeError("cannot build")
        return original(self, line, *args, **kwargs)

    monkeypatch.setattr(EngineRuntime, "build_job", build)
    result = run(project, "    WATCH the steps after they end\n", "    THEN work\n")
    assert (result.status, result.exit_status) == ("passed", 0), result.explain()
    assert commits(result) == ["work"]
    assert "cannot build" in (result.dir / "skein.log").read_text()


def test_a_gate_that_cannot_be_built_vetoes_the_line(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = EngineRuntime.build_job

    def build(self: EngineRuntime, line: Any, *args: Any, **kwargs: Any) -> Any:
        if line.line.keyword == "WATCH":
            raise RuntimeError("cannot build")
        return original(self, line, *args, **kwargs)

    monkeypatch.setattr(EngineRuntime, "build_job", build)
    result = run(project, "    WATCH the first gate\n", "    THEN work\n")
    assert (result.status, result.exit_status) == ("failed", 1)
    assert result.failure.reason == "vetoed" and "cannot build" in result.failure.message
    assert commits(result) == []
