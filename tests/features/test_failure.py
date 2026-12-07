from pathlib import Path
from typing import Any

from skein.api import Run
from skein.testing import run_feature
from tests.features.support import feature, local_steps

STEPS = '''from skein import Result, then


@then("count wrongly", outputs={"n": int})
def count_wrongly(ctx):
    """Return text where a number is declared."""
    return Result(0, outputs={"n": "seven"})


@then("return a large text", outputs={"text": str})
def large_text(ctx):
    """Return 2 MiB of text."""
    return Result(0, outputs={"text": "x" * (2 * 1024 * 1024)})
'''


def attempts(run: Run) -> list[dict[str, Any]]:
    return [attempt for execution in run.executions for attempt in execution["attempts"]]


def test_row_23_bad_output(sample: Path) -> None:
    local_steps(sample, STEPS)
    run = run_feature(feature(sample, "  Scenario: Main\n    Then count wrongly\n"), root=sample)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "n" in (run.failure.message or "")
    assert len(attempts(run)) == 1
    assert attempts(run)[0]["result"]["retryable"] is False


def test_row_52_oversized_output(sample: Path) -> None:
    local_steps(sample, STEPS)
    run = run_feature(
        feature(sample, "  Scenario: Main\n    Then return a large text\n"), root=sample
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "File" in (run.failure.message or "")
    assert len(attempts(run)) == 1
    assert attempts(run)[0]["result"]["retryable"] is False
    assert not run.context or "large_text" not in run.context.outputs
