import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.kinds.task import TaskKind
from skein.storage.journal import Journal, JournalError

STEPS = '''from skein import Result, then

@then("start counting", outputs={"n": int})
def start(ctx):
    """Start."""
    ctx.log.info("starting")
    return Result(0, outputs={"n": 1})

@then("add {x:int}", outputs={"n": int})
def add(ctx, x):
    """Add one."""
    return Result(0, outputs={"n": x + 1})

@then("finish with {x:int}")
def finish(ctx, x):
    """Finish."""

@then("break")
def broken(ctx):
    """Fail."""
    raise RuntimeError("boom")
'''


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/counting.py").write_text(STEPS)
    return Skein(tmp_path)


def feature(project: Skein, body: str) -> Path:
    path = Path(project.root) / "test.feature"
    path.write_text("Feature: Test\n  Scenario: Main\n" + body)
    return path


THREE = "    Then start counting\n    Then add {start.n}\n    Then finish with {add.n}\n"


def test_three_lines_run_and_leave_the_documented_folder(project: Skein) -> None:
    run = project.run(feature(project, THREE), executor="inline")
    assert (run.status, run.exit_status) == ("passed", 0)
    assert run.path == ("Main",)
    assert run.outputs("add") == {"n": 2}
    assert run.dir is not None and run.dir.parent == Path(project.root) / ".runs"
    assert run.dir.name == run.id

    data = json.loads((run.dir / "run.json").read_text())
    assert data["status"] == "passed" and data["exit_status"] == 0
    assert data["path"] == ["Main"] and data["dry_run"] is False
    assert {"started", "finished", "metrics"} <= data.keys()

    plan = json.loads((run.dir / "plan.json").read_text())
    assert plan["hash"] and len(plan["lines"]) == 3
    assert [line["step_id"] for line in plan["lines"]] == [
        line.step_id for line in project.plan(run.dir.parent.parent / "test.feature").lines
    ]

    types = [record["type"] for record in Journal(run.dir / "journal.jsonl").read()]
    assert types[0] == "run.started" and types[-1] == "run.finished"
    assert types[1:-1] == ["line.started", "attempt.started", "attempt.finished", "commit"] * 2 + [
        "line.started",
        "attempt.started",
        "attempt.finished",
        "commit",
    ]

    root = json.loads((run.dir / "context/root.json").read_text())
    assert root["outputs"]["add"] == {"n": 2} and root["version"] == 4
    attempt = run.dir / "steps/0001-start/attempt-1"
    assert {"job.json", "result.json", "step.log"} <= {p.name for p in attempt.iterdir()}
    assert "starting" in (attempt / "step.log").read_text()
    assert json.loads((attempt / "result.json").read_text())["outputs"] == {"n": 1}
    assert (run.dir / "steps/0003-finish/attempt-1/result.json").exists()
    assert not (run.dir / "lock").exists()

    executions = run.executions
    assert [e["execution"] for e in executions] == [1, 2, 3]
    assert executions[1]["attempts"][0]["result"]["outputs"] == {"n": 2}


def test_a_failed_line_ends_the_run(project: Skein) -> None:
    run = project.run(
        feature(project, "    Then start counting\n    Then break\n    Then add 1\n"),
        executor="inline",
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "boom" in (run.failure.message or "")
    assert [e["execution"] for e in run.executions] == [1, 2]
    with pytest.raises(KeyError):
        run.outputs("add")
    assert run.dir is not None
    assert json.loads((run.dir / "run.json").read_text())["failure"]["reason"] == "error"


def test_an_exception_in_a_kind_fails_the_line(project: Skein, monkeypatch: Any) -> None:
    def explode(*args: Any) -> Any:
        raise RuntimeError("kind bug")

    monkeypatch.setattr(TaskKind, "execute", explode)
    run = project.run(feature(project, THREE), executor="inline")
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert run.dir is not None
    log = (run.dir / "skein.log").read_text()
    assert "Traceback" in log and "kind bug" in log


def test_an_invalid_plan_creates_no_run_folder(project: Skein) -> None:
    run = project.run(feature(project, "    Then no such step\n"), executor="inline")
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert run.problems and run.dir is None and run.id is None
    assert not (Path(project.root) / ".runs").exists()


def test_a_journal_error_is_an_internal_error(project: Skein, monkeypatch: Any) -> None:
    original = Journal.append

    def append(self: Journal, type: str, **data: Any) -> None:
        if type == "commit":
            raise JournalError("disk full")
        original(self, type, **data)

    monkeypatch.setattr(Journal, "append", append)
    run = project.run(feature(project, THREE), executor="inline")
    assert (run.status, run.exit_status) == ("failed", 4)
    assert run.dir is not None
    assert "disk full" in (run.dir / "skein.log").read_text()
    assert run.dir is not None
    assert json.loads((run.dir / "run.json").read_text())["exit_status"] == 4


def test_the_run_lock_is_held_while_lines_run(project: Skein, monkeypatch: Any) -> None:
    seen: list[bool] = []
    original = TaskKind.execute

    def execute(self: TaskKind, line: Any, frame: Any, rt: Any) -> Any:
        seen.append(rt.store.exists("lock"))
        return original(self, line, frame, rt)

    monkeypatch.setattr(TaskKind, "execute", execute)
    assert project.run(feature(project, THREE), executor="inline").status == "passed"
    assert seen == [True, True, True]
