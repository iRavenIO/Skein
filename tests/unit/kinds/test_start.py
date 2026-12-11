import io
import json
from pathlib import Path

import pytest

from skein import Skein
from skein.storage.journal import Journal
from skein.storage.logs import Console

STEPS = '''from skein import Result, start, then


@start("a merge request is opened in {repo}", outputs={"iid": str})
def opened(ctx, repo, event: str = "", project: str = "", mr_iid: str = ""):
    """Match a merge request event for one project."""
    if event == "boom":
        raise RuntimeError("cannot read the event")
    if event != "merge_request_event" or project != repo:
        return Result.skip(f"event {event!r} in {project!r}")
    return Result(0, outputs={"iid": mr_iid})


@then("report {iid}", outputs={"seen": str})
def report(ctx, iid):
    """Report."""
    return Result(0, outputs={"seen": iid})
'''

FEATURE = """FEATURE: Test
  BACKGROUND:
    ON [failed]
      GO to [Handler]

  SCENARIO: Main
    START a merge request is opened in group/app
    THEN report {opened.iid}

  SCENARIO: Handler
    THEN report "handled"
      AS [handled]
"""


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text(
        '[inputs.env]\nevent = "CI_PIPELINE_SOURCE"\nproject = "CI_PROJECT_PATH"\n'
    )
    (tmp_path / "steps/start.py").write_text(STEPS)
    (tmp_path / "test.feature").write_text(FEATURE)
    return Skein(tmp_path)


def journal_types(run_dir: Path | None) -> list[str]:
    assert run_dir is not None
    return [record["type"] for record in Journal(run_dir / "journal.jsonl").read()]


def test_a_match_commits_outputs_and_the_run_goes_on(project: Skein) -> None:
    inputs = {"event": "merge_request_event", "project": "group/app", "mr_iid": "7"}
    run = project.run("test.feature", inputs, executor="inline")
    assert (run.status, run.exit_status) == ("passed", 0)
    assert run.outputs("opened") == {"iid": "7"}
    assert run.outputs("report") == {"seen": "7"}
    assert [e["line"] for e in run.executions] == [7, 8]


def test_a_skip_ends_the_run_with_its_reason(project: Skein) -> None:
    stream = io.StringIO()
    inputs = {"event": "push", "project": "group/app"}
    run = project.run("test.feature", inputs, executor="inline", console=Console(stream))
    assert (run.status, run.exit_status) == ("skipped", 0)
    assert run.reason == "event 'push' in 'group/app'"
    assert [e["line"] for e in run.executions] == [7]
    with pytest.raises(KeyError):
        run.outputs("opened")
    assert run.dir is not None
    data = json.loads((run.dir / "run.json").read_text())
    assert data["status"] == "skipped" and data["exit_status"] == 0
    assert data["reason"] == "event 'push' in 'group/app'"
    assert "skipped: event 'push' in 'group/app'" in stream.getvalue()
    assert journal_types(run.dir) == [
        "run.started",
        "line.started",
        "attempt.started",
        "attempt.finished",
        "run.finished",
    ]


def test_an_error_fails_the_run_without_handlers(project: Skein) -> None:
    run = project.run("test.feature", {"event": "boom"}, executor="inline")
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "cannot read the event" in run.failure.message
    assert run.failure.step == "opened"
    assert [e["line"] for e in run.executions] == [7]
    with pytest.raises(KeyError):
        run.outputs("handled")


def test_extra_parameters_come_from_inputs_env(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CI_PIPELINE_SOURCE", "merge_request_event")
    monkeypatch.setenv("CI_PROJECT_PATH", "group/app")
    run = project.run("test.feature", {"mr_iid": "9"}, executor="inline")
    assert run.status == "passed"
    assert run.outputs("opened") == {"iid": "9"}


def test_inputs_win_over_inputs_env(project: Skein, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI_PIPELINE_SOURCE", "merge_request_event")
    monkeypatch.setenv("CI_PROJECT_PATH", "group/app")
    run = project.run("test.feature", {"project": "other/app"}, executor="inline")
    assert run.status == "skipped"
    assert run.reason == "event 'merge_request_event' in 'other/app'"
