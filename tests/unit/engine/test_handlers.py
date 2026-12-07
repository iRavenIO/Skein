import json
import re
from pathlib import Path
from typing import Any

import pytest

from skein import Skein

STEPS = '''from skein import Result, then

@then("refuse {text}")
def refuse(ctx, text):
    """Fail on purpose."""
    return Result.fail(f"refused {text}")

@then("note {text}", outputs={"text": str})
def note(ctx, text):
    """Note a text."""
    return Result(0, outputs={"text": text})
'''

REPORT = """  Scenario: Report
    Then note {run.failure.step} {run.failure.reason} {run.failure.message}
      As: note_report
"""


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/steps.py").write_text(STEPS)
    return Skein(tmp_path)


def run(project: Skein, body: str) -> Any:
    path = Path(project.root) / "test.feature"
    path.write_text("Feature: Test\n" + body)
    result = project.run(path, {"items": ["a", "b"]}, executor="inline")
    assert not result.problems, result.problems
    return result


def journal(result: Any) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (result.dir / "journal.jsonl").read_text().splitlines()]


def test_local_handler_recovers_and_sees_the_failure(project: Skein) -> None:
    result = run(
        project,
        "  Scenario: Main\n"
        "    Then refuse it\n"
        "      On fail go to: Recover\n"
        "  Scenario: Recover\n"
        "    Then note {run.failure.step}/{run.failure.reason}/{run.failure.message}\n"
        "      As: recovered\n",
    )
    assert result.status == "passed" and result.failure is None
    assert result.path == ("Main", "Recover")
    assert result.outputs("recovered") == {"text": "refuse/failed/refused it"}
    jump = next(r for r in journal(result) if r["type"] == "jump")
    assert jump["failure"]["reason"] == "failed" and jump["failure"]["step"] == "refuse"


def test_global_handler_runs_once_and_the_run_fails(project: Skein) -> None:
    result = run(
        project,
        "  Background:\n    On fail go to: Report\n"
        "  Scenario: Main\n    Then refuse it\n    Then note never\n" + REPORT,
    )
    assert result.status == "failed" and result.exit_status == 1
    assert result.path == ("Main", "Report")
    assert result.outputs("note_report") == {"text": "refuse failed refused it"}
    assert result.failure.reason == "failed" and result.failure.step == "refuse"
    lines = [e["line"] for e in result.executions]
    assert lines == [5, 8]


def test_a_failing_handler_ends_the_run_without_looping(project: Skein) -> None:
    result = run(
        project,
        "  Background:\n    On fail go to: Report\n"
        "  Scenario: Main\n    Then refuse first\n"
        "  Scenario: Report\n    Then refuse again\n      As: refuse_again\n",
    )
    assert result.status == "failed"
    assert result.path == ("Main", "Report")
    assert len(result.executions) == 2
    assert result.failure.message == "refused first"
    log = (result.dir / "skein.log").read_text()
    assert "the handler scenario failed: failed: refused again" in log


def test_without_any_handler_the_run_ends_failed(project: Skein) -> None:
    result = run(project, "  Scenario: Main\n    Then refuse it\n    Then note never\n")
    assert result.status == "failed" and result.path == ("Main",)
    assert len(result.executions) == 1


def test_fail_with_fails_the_line_with_reason_fail_line(project: Skein) -> None:
    result = run(
        project,
        "  Background:\n    On fail go to: Report\n"
        '  Scenario: Main\n    Fail with "not today"\n' + REPORT,
    )
    assert result.status == "failed"
    assert result.failure.reason == "fail_line" and result.failure.message == "not today"
    assert result.outputs("note_report")["text"].endswith("fail_line not today")


def test_failure_moves_outward_through_two_call_levels(project: Skein) -> None:
    result = run(
        project,
        "  Background:\n    On fail go to: Report\n"
        '  Scenario: Main\n    Run "Outer"\n      On fail go to: Recover\n'
        '  Scenario: Outer\n    Run "Inner"\n    Then note never\n      As: note_outer\n'
        "  Scenario: Inner\n    Then refuse deep\n    Then note never\n      As: note_inner\n"
        "  Scenario: Recover\n    Then note {run.failure.step} {run.failure.message}\n"
        "      As: recovered\n" + REPORT,
    )
    assert result.status == "passed"
    assert result.path == ("Main", "Outer", "Inner", "Recover")
    assert result.outputs("recovered") == {"text": "refuse refused deep"}
    types = [r["type"] for r in journal(result) if r["type"] in ("call", "return", "jump")]
    assert types == ["call", "call", "return", "return", "jump"]


def test_unhandled_failure_in_a_called_frame_reaches_the_global_handler(project: Skein) -> None:
    result = run(
        project,
        "  Background:\n    On fail go to: Report\n"
        '  Scenario: Main\n    Run "Inner"\n'
        "  Scenario: Inner\n    Then refuse deep\n" + REPORT,
    )
    assert result.status == "failed"
    assert result.path == ("Main", "Inner", "Report")
    assert result.outputs("note_report") == {"text": "refuse failed refused deep"}


def test_each_line_with_a_local_handler(project: Skein) -> None:
    result = run(
        project,
        '  Scenario: Main\n    Each item in {input.items} run "Pass"\n'
        "      On fail go to: Recover\n"
        "  Scenario: Pass\n    Then refuse {each.item}\n"
        "  Scenario: Recover\n    Then note {run.failure.message}\n      As: recovered\n",
    )
    assert result.status == "passed"
    assert result.outputs("recovered")["text"].startswith("pass 1, item index 0: refused")


def test_only_decide_reads_routes_and_handlers() -> None:
    source = Path(__file__).parents[3] / "src/skein"
    offenders = [
        str(path.relative_to(source))
        for folder in ("engine", "kinds")
        for path in (source / folder).rglob("*.py")
        if path.name != "decide.py" and re.search(r"\bon_fail\b|\.routes\b", path.read_text())
    ]
    assert offenders == []
