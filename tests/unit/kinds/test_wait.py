import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.engine.runtime import EngineRuntime
from skein.storage.journal import Journal
from skein.storage.logs import Console

STEPS = '''from skein import Result, Wait, wait


@wait("for the third check", poll="10s", outputs={"checks": int})
def third(ctx):
    """Done on the third check."""
    if ctx.attempt < 3:
        return False
    return Result(0, outputs={"checks": ctx.attempt})


@wait("forever", poll="10s")
def forever(ctx):
    """Never done."""
    return False


@wait("through {errors:int} errors", poll="10s")
def flaky(ctx, errors):
    """Raise on the first checks, then finish."""
    if ctx.attempt <= errors:
        raise RuntimeError(f"check {ctx.attempt} broke")
    return True


@wait("for errors between pending checks", poll="10s")
def mixed(ctx):
    """Error, pending, error, pending, error, done."""
    if ctx.attempt in (1, 3, 5):
        raise RuntimeError("broke")
    return ctx.attempt == 6


class AskFirst(Wait):
    """Ask once, then wait."""

    pattern = "after asking"
    poll = "10s"
    outputs = {"answer": str}

    def begin(self, ctx):
        ctx.log.info("asked")

    def check(self, ctx):
        if ctx.attempt < 2:
            return False
        return Result(0, outputs={"answer": "yes"})

    def cleanup(self, ctx):
        return None


class BrokenAsk(Wait):
    """Asking fails."""

    pattern = "after a broken ask"

    def begin(self, ctx):
        raise RuntimeError("cannot ask")

    def check(self, ctx):
        return True
'''


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    now = [datetime(2026, 1, 1, tzinfo=UTC)]

    def sleep(self: EngineRuntime, seconds: float) -> None:
        now[0] += timedelta(seconds=seconds)

    monkeypatch.setattr(EngineRuntime, "now", lambda self: now[0])
    monkeypatch.setattr(EngineRuntime, "sleep", sleep)
    return now


@pytest.fixture
def project(tmp_path: Path, clock: list[datetime]) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/waiting.py").write_text(STEPS)
    return Skein(tmp_path)


def run(project: Skein, body: str, console: Console | None = None) -> Any:
    path = Path(project.root) / "test.feature"
    path.write_text("Feature: Test\n  Scenario: Main\n" + body)
    planned = project.plan(path)
    assert not planned.problems, planned.problems
    return project.run(path, executor="inline", console=console)


def phases(result: Any) -> list[str]:
    return [a["phase"] for e in result.executions for a in e["attempts"]]


def test_done_on_the_third_check(project: Skein, clock: list[datetime]) -> None:
    start = clock[0]
    stream = io.StringIO()
    result = run(project, "    Wait for the third check\n", Console(stream))
    assert (result.status, result.exit_status) == ("passed", 0)
    assert result.outputs("third") == {"checks": 3}
    assert phases(result) == ["check"] * 3
    assert clock[0] - start == timedelta(seconds=20)
    checked = [
        r for r in Journal(result.dir / "journal.jsonl").read() if r["type"] == "wait.checked"
    ]
    assert len(checked) == 3
    assert checked[0]["state"]["deadline"] == (start + timedelta(hours=1)).isoformat()
    assert checked[-1]["state"]["checks"] == 2
    assert "third: waiting for for the third check, next check in 10 s, 3600 s left" in (
        stream.getvalue()
    )
    assert (result.dir / "steps/0001-third/check-3/result.json").exists()


def test_the_deadline_fails_the_line_with_timeout(project: Skein, clock: list[datetime]) -> None:
    start = clock[0]
    result = run(project, "    Wait forever\n      Timeout 25 s\n")
    assert result.status == "failed"
    assert result.failure.reason == "timeout"
    # Checks at 0, 10, 20 and at the deadline, 25.
    assert phases(result) == ["check"] * 4
    assert clock[0] - start == timedelta(seconds=25)


def test_begin_runs_once(project: Skein) -> None:
    result = run(project, "    Wait after asking\n")
    assert result.status == "passed"
    assert result.outputs("ask_first") == {"answer": "yes"}
    assert phases(result) == ["begin", "check", "check"]
    assert [h["phase"] for h in result.executions[0]["hooks"]] == ["cleanup"]
    assert "asked" in (result.dir / "steps/0001-ask_first/begin-1/step.log").read_text()


def test_a_failed_begin_fails_the_line_after_its_attempts(project: Skein) -> None:
    result = run(project, "    Wait after a broken ask\n")
    assert result.status == "failed"
    assert result.failure.reason == "error"
    assert "cannot ask" in result.failure.message
    assert phases(result) == ["begin"] * 3


def test_a_failed_check_is_retried_on_the_next_poll(project: Skein) -> None:
    result = run(project, "    Wait through 2 errors\n")
    assert result.status == "passed"
    assert phases(result) == ["check"] * 3


def test_three_failed_checks_in_a_row_fail_the_line(project: Skein) -> None:
    result = run(project, "    Wait through 5 errors\n")
    assert result.status == "failed"
    assert result.failure.reason == "error"
    assert "check 3 broke" in result.failure.message
    assert phases(result) == ["check"] * 3


def test_a_pending_check_resets_the_failures(project: Skein) -> None:
    result = run(project, "    Wait for errors between pending checks\n")
    assert result.status == "passed"
    assert phases(result) == ["check"] * 6
