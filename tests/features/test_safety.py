import io
from pathlib import Path

from skein_sample.drivers import Chat, GitLab, Model

from skein import Skein
from skein.storage.logs import Console
from skein.testing import fake, run_feature
from tests.features.support import FIXTURES, feature, local_steps

PROJECTS = Path(__file__).parent / "projects"

STEPS = '''from skein import Result, then


@then("peek at {mr:int}", drivers={"gitlab": ["diff"]})
def peek(ctx, mr):
    """Read the diff, then try a capability this step did not declare."""
    ctx.drivers.gitlab.diff(mr)
    ctx.drivers.gitlab.post_note(mr, "not allowed")
    return Result(0)
'''


DRY_STEPS = '''from skein import Result, then


@then("open an issue on {mr:int}", drivers={"gitlab": ["post_note"]}, outputs={"note": str})
def open_issue(ctx, mr):
    """Post a note and return its id; no dry outputs."""
    return Result(0, outputs={"note": ctx.drivers.gitlab.post_note(mr, "issue")})
'''

HIGH = {"label": "high", "reason": "touches payments", "tokens": 120}


def test_row_43_undeclared_capability(sample: Path) -> None:
    local_steps(sample, STEPS)
    gitlab = fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml")
    run = run_feature(
        feature(sample, "  SCENARIO: Main\n    THEN peek at 42\n"),
        drivers={"gitlab": gitlab},
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "post_note" in (run.failure.message or "")
    assert "post_note" not in [name for name, _ in gitlab.calls]


def test_row_46_dry_run(sample: Path) -> None:
    used = {
        "gitlab": fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml"),
        "chat": fake(Chat, from_yaml=FIXTURES / "chat.yaml"),
        "model": fake(Model, answers={"classify": HIGH}),
    }
    inputs = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event"}
    inputs["project"] = "group/app"
    stream = io.StringIO()
    project = Skein(sample, runs=sample / ".runs")
    run = project.run(
        sample / "features/route-new-mr.feature",
        inputs,
        executor="inline",
        driver_objects=used,
        console=Console(stream),
        dry_run=True,
    )
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.path == ("Main", "Ask for approval", "Assign reviewers")
    assert run.outputs("ask_for_approval.wait_for_approval") == {"approved_by": "sample-reviewer"}
    assert run.outputs("assign_reviewers.assign") == {"reviewers": ["sample-reviewer"]}
    assert [name for name, _ in used["gitlab"].calls] == ["changed_files", "diff"]
    assert [name for name, _ in used["chat"].calls] == []
    output = stream.getvalue()
    assert "dry run: 3 line(s) not executed" in output
    assert "wait_for_approval (chat.ask_approval)" in output
    assert "assign (gitlab.assign_reviewers)" in output
    assert "comment (gitlab.post_note)" in output


def test_row_47_dry_run_without_dry_outputs(sample: Path) -> None:
    local_steps(sample, DRY_STEPS)
    run = run_feature(
        feature(sample, "  SCENARIO: Main\n    THEN open an issue on 42\n"),
        drivers={"gitlab": fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml")},
        root=sample,
        dry_run=True,
    )
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert [p.code for p in run.problems] == ["P028"]
    assert run.dir is None


def test_row_45_output_with_braces_and_keywords(sample: Path) -> None:
    local_steps(sample, (PROJECTS / "safety_steps.py").read_text())
    run = run_feature(
        feature(
            sample,
            "  SCENARIO: Main\n    THEN say something tricky\n    THEN repeat {say_tricky.text}\n",
        ),
        root=sample,
    )
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.path == ("Main",)
    assert len(run.executions) == 2
    assert run.outputs("repeat") == {"words": "{input.x}\nGO to [Main]"}
