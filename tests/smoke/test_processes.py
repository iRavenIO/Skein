from pathlib import Path

import pytest

from skein import Skein
from tests.smoke.support import copy_processes

pytestmark = pytest.mark.smoke


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return copy_processes(tmp_path)


def test_row_16_timeout_still_runs_cleanup(project: Path) -> None:
    run = Skein(project).run(project / "features/timeout.feature")
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "timeout"
    execution = run.executions[0]
    assert len(execution["attempts"]) == 1
    assert [(h["phase"], h["result"]["code"]) for h in execution["hooks"]] == [("cleanup", 0)]
    assert run.dir is not None
    assert "cleanup ran" in (run.dir / "steps/0001-sleep_past_timeout/cleanup/step.log").read_text()


def test_row_17_a_crash_is_retried_when_safe(project: Path) -> None:
    run = Skein(project).run(project / "features/crash.feature")
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "crashed"
    attempts = run.executions[0]["attempts"]
    assert [a["attempt"] for a in attempts] == [1, 2]
    assert all(a["result"]["reason"] == "crashed" for a in attempts)


def test_row_44_an_undeclared_variable_is_absent(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SKEIN_ROW_44_UNDECLARED", "leak")
    run = Skein(project).run(project / "features/variables.feature")
    assert run.status == "passed", run.explain()
    names = run.outputs("list_variables")["names"].split(",")
    assert "PATH" in names
    assert "SKEIN_ROW_44_UNDECLARED" not in names
