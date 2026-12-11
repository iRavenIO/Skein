import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.engine.runtime import EngineRuntime
from skein.storage.journal import Journal

STEPS = '''from pathlib import Path

from skein import Result, then, wait


@then("start with {n:int}", outputs={"n": int})
def start(ctx, n):
    """Start."""
    return Result(0, outputs={"n": n}, metrics={"tokens": 1})


@wait("for the answer in {file}", poll="10s", timeout="1h", outputs={"answer": str})
def answer(ctx, file):
    """Done when the file holds an answer."""
    text = Path(file).read_text().strip()
    if text == "pending":
        return False
    return Result(0, outputs={"answer": text})


@then("finish with {answer} and {n:int}", outputs={"done": str})
def finish(ctx, answer, n):
    """Finish."""
    return Result(0, outputs={"done": f"{answer}-{n}"})
'''

FEATURE = """FEATURE: Test
  SCENARIO: Main
    THEN start with 4
    RUN [Ask]
      AS [asked]
    THEN finish with {ask.answer.answer} and {start.n}

  SCENARIO: Ask
    WAIT for the answer in {input.file}
"""


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    now = [datetime(2026, 1, 1, tzinfo=UTC)]
    monkeypatch.setattr(EngineRuntime, "now", lambda self: now[0])
    monkeypatch.setattr(EngineRuntime, "sleep", lambda self, s: None)
    return now


@pytest.fixture
def project(tmp_path: Path, clock: list[datetime]) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text('[skein]\nwait = "exit"\n')
    (tmp_path / "steps/pausing.py").write_text(STEPS)
    (tmp_path / "test.feature").write_text(FEATURE)
    (tmp_path / "answer.txt").write_text("pending\n")
    return Skein(tmp_path)


def start(project: Skein) -> Any:
    file = str(Path(project.root) / "answer.txt")
    return project.run("test.feature", {"file": file}, executor="inline")


def records(run: Any) -> list[dict[str, Any]]:
    return list(Journal(run.dir / "journal.jsonl").read())


def checks(run: Any) -> int:
    return sum(
        1 for r in records(run) if r["type"] == "attempt.finished" and "/check/" in r["job_id"]
    )


def test_a_wait_that_is_not_done_pauses_the_run(project: Skein, clock: list[datetime]) -> None:
    run = start(project)
    assert (run.status, run.exit_status) == ("paused", 3)
    assert records(run)[-1]["type"] == "run.paused"
    assert not any(r["type"] == "run.finished" for r in records(run))
    data = json.loads((run.dir / "run.json").read_text())
    assert data["status"] == "paused" and data["exit_status"] == 3
    assert data["waiting"]["text"] == "WAIT for the answer in {input.file}"
    assert data["waiting"]["deadline"] == (clock[0] + timedelta(hours=1)).isoformat()
    assert checks(run) == 1
    assert project.list_runs("paused") == [
        {
            "id": run.id,
            "feature": data["feature"],
            "status": "paused",
            "started": data["started"],
            "waiting_for": "WAIT for the answer in {input.file}",
            "deadline": data["waiting"]["deadline"],
        }
    ]


def test_resume_not_done_pauses_again(project: Skein) -> None:
    run = start(project)
    again = project.resume(run.id, executor="inline")
    assert (again.status, again.exit_status) == ("paused", 3)
    assert again.id == run.id and again.dir == run.dir
    assert checks(run) == 2
    types = [r["type"] for r in records(run)]
    assert types.count("run.resumed") == 1 and types[-1] == "run.paused"


def test_resume_done_continues_to_the_end(project: Skein) -> None:
    run = start(project)
    (Path(project.root) / "answer.txt").write_text("yes\n")
    done = project.resume(run.id, executor="inline")
    assert (done.status, done.exit_status) == ("passed", 0)
    assert done.outputs("finish") == {"done": "yes-4"}
    assert done.path == ("Main", "Ask")
    data = json.loads((run.dir / "run.json").read_text())
    assert data["status"] == "passed" and data["metrics"] == {"tokens": 1}
    assert records(run)[-1]["type"] == "run.finished"
    root = json.loads((run.dir / "context/root.json").read_text())
    assert root["outputs"]["finish"] == {"done": "yes-4"}


def test_a_deadline_that_passed_while_paused_fails_the_line(
    project: Skein, clock: list[datetime]
) -> None:
    run = start(project)
    clock[0] += timedelta(hours=2)
    late = project.resume(run.id, executor="inline")
    assert (late.status, late.exit_status) == ("failed", 1)
    assert late.failure is not None and late.failure.reason == "timeout"
    assert checks(run) == 2


def test_resume_refuses_a_run_that_is_not_paused(project: Skein) -> None:
    run = start(project)
    (Path(project.root) / "answer.txt").write_text("yes\n")
    assert project.resume(run.id, executor="inline").status == "passed"
    refused = project.resume(run.id, executor="inline")
    assert (refused.status, refused.exit_status) == ("invalid", 2)
    assert "not paused" in refused.problems[0].message
    missing = project.resume("no-such-run", executor="inline")
    assert missing.exit_status == 2


def test_cli_resume_paused_and_runs(
    project: Skein, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    first, second = start(project), start(project)
    monkeypatch.chdir(project.root)
    assert main(["runs", "--status", "paused"]) == 0
    listed = capsys.readouterr().out
    assert first.id in listed and second.id in listed
    assert "WAIT for the answer in {input.file}" in listed
    assert main(["resume", "--paused"]) == 3
    (Path(project.root) / "answer.txt").write_text("yes\n")
    assert main(["resume", first.id]) == 0
    capsys.readouterr()
    assert main(["runs", "--status", "paused"]) == 0
    listed = capsys.readouterr().out
    assert first.id not in listed and second.id in listed


def test_wait_on_the_command_line_overrides_the_config(project: Skein) -> None:
    blocking = Skein(project.root, wait="block")
    (Path(project.root) / "answer.txt").write_text("yes\n")
    file = str(Path(project.root) / "answer.txt")
    assert blocking.run("test.feature", {"file": file}, executor="inline").status == "passed"
