"""Dry run: the planner check and the lines a dry run does not execute."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from skein_sample.drivers import Chat, GitLab, Model

from skein import Skein
from skein.cli import main
from skein.storage.journal import Journal
from skein.testing import run_feature
from tests.features.support import FIXTURES, copy_sample, feature, local_steps

STEPS = '''from skein import Result, then


@then("open an issue", drivers={"gitlab": ["post_note"]}, outputs={"issue": int})
def open_issue(ctx):
    """Open an issue; no dry outputs."""
    return Result(0, outputs={"issue": ctx.drivers.gitlab.post_note(1, "x") and 1})


@then(
    "open a typed issue",
    drivers={"gitlab": ["post_note"]},
    outputs={"issue": int},
    dry_outputs={"issue": "one"},
)
def open_typed(ctx):
    """Open an issue; dry outputs of the wrong type."""
    return Result(0, outputs={"issue": 1})


@then("check the dry run flag", outputs={"dry": bool})
def flag(ctx):
    """Report ctx.dry_run."""
    return Result(0, outputs={"dry": ctx.dry_run})
'''

BODY = """  Scenario: Main
    Then score the check tests
    Then assign 2 reviewers from {config.gitlab.group}
    Then comment hello on 42
    Wait for approval from {assign.reviewers}
    Then check the dry run flag
"""


def drivers() -> dict[str, Any]:
    def answers(name: str) -> dict[str, Any]:
        loaded: dict[str, Any] = yaml.safe_load((FIXTURES / f"{name}.yaml").read_text())
        answers: dict[str, Any] = loaded["answers"]
        return answers

    return {
        "gitlab": fake(GitLab, answers("gitlab")),
        "chat": fake(Chat, answers("chat")),
        "model": fake(Model, answers("model")),
    }


def fake(contract: Any, answers: dict[str, Any]) -> Any:
    from skein.sdk.fakes import fake as make

    return make(contract, answers=answers)


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    root = copy_sample(tmp_path)
    local_steps(root, STEPS)
    return root


def test_a_step_with_outputs_and_no_dry_outputs_is_a_plan_problem(sample: Path) -> None:
    path = feature(
        sample, "  Scenario: Main\n    Then open an issue\n    Then open a typed issue\n"
    )
    project = Skein(sample, runs=sample / ".runs")
    assert project.plan(path).ok
    run = project.run(path, executor="inline", driver_objects=drivers(), dry_run=True)
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert [p.code for p in run.problems] == ["P028", "P028"]
    assert "no dry_outputs" in run.problems[0].message
    assert "issue" in run.problems[1].message
    assert not (sample / ".runs").exists()


def test_read_only_steps_run_and_the_rest_use_dry_outputs(sample: Path) -> None:
    used = drivers()
    run = run_feature(feature(sample, BODY), drivers=used, root=sample, dry_run=True)
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert [name for name, _ in used["model"].calls] == ["score"]
    assert used["gitlab"].calls == [] and used["chat"].calls == []
    assert run.outputs("assign") == {"reviewers": ["sample-reviewer"]}
    assert run.outputs("wait_for_approval") == {"approved_by": "sample-reviewer"}
    assert run.outputs("flag") == {"dry": True}
    assert run.dir is not None
    records = list(Journal(run.dir / "journal.jsonl").read())
    skipped = [r for r in records if r.get("skipped") == "dry-run"]
    assert [r["capabilities"] for r in skipped] == [
        ["gitlab.assign_reviewers"],
        ["gitlab.post_note"],
        ["chat.ask_approval"],
    ]
    assert not list(run.dir.glob("steps/0002-assign/attempt-1"))
    assert json.loads((run.dir / "run.json").read_text())["dry_run"] is True


def test_the_summary_lists_the_lines_not_executed(
    sample: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = feature(sample, BODY)
    monkeypatch.chdir(sample)
    assert main(["run", str(path), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dry run: 3 line(s) not executed" in out
    assert "line 5 comment (gitlab.post_note)" in out
    assert "line 4 assign (gitlab.assign_reviewers)" in out
