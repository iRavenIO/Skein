from pathlib import Path

from skein_sample.drivers import GitLab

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


def test_row_43_undeclared_capability(sample: Path) -> None:
    local_steps(sample, STEPS)
    gitlab = fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml")
    run = run_feature(
        feature(sample, "  Scenario: Main\n    Then peek at 42\n"),
        drivers={"gitlab": gitlab},
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "post_note" in (run.failure.message or "")
    assert "post_note" not in [name for name, _ in gitlab.calls]


def test_row_45_output_with_braces_and_keywords(sample: Path) -> None:
    local_steps(sample, (PROJECTS / "safety_steps.py").read_text())
    run = run_feature(
        feature(
            sample,
            "  Scenario: Main\n    Then say something tricky\n    Then repeat {say_tricky.text}\n",
        ),
        root=sample,
    )
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.path == ("Main",)
    assert len(run.executions) == 2
    assert run.outputs("repeat") == {"words": "{input.x}\nGo to: Main"}
