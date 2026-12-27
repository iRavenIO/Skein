"""Stage 12, T12.4: a driver gets config, log, metrics and project_root from the worker."""

from pathlib import Path

import pytest

from skein import Driver
from skein.api import Run
from skein.testing import fake, run_flow
from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    Notes,
    clean_environment,
    run,
    set_environment,
    settings_project,
)

COUNT = """
  SCENARIO: Main
    THEN count the notes 5
"""
FAILING = """
  SCENARIO: Main
    THEN count 7 notes and fail
"""


def started(tmp_path: Path, body: str, monkeypatch: pytest.MonkeyPatch) -> Run:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    return run(root, feature(root, body))


def test_a_driver_logs_adds_a_metric_and_reads_the_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = started(tmp_path, COUNT, monkeypatch)
    assert result.status == "passed", result.explain()
    assert result.outputs("count_the_notes") == {"seen": True}  # project_root is the project
    assert result.dir is not None
    log = next(result.dir.glob("steps/*/attempt-1/step.log")).read_text()
    assert "[notes] counting 5 notes" in log


def test_the_drivers_metrics_are_summed_with_the_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = started(tmp_path, COUNT, monkeypatch)
    assert result.context is not None
    assert result.context.metrics == {
        "notes": 6,
        "driver_calls": 1,
    }  # the step added 1, the driver 5
    assert result.dir is not None
    assert '"notes": 6' in (result.dir / "run.json").read_text()


def test_hook_drivers_get_the_services_but_their_metrics_are_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = started(tmp_path, FAILING, monkeypatch)
    assert result.status == "failed"
    assert result.dir is not None
    for hook in ("on_failure", "cleanup"):
        assert (result.dir / f"steps/0001-count_then_fail/{hook}/job.json").exists()
        log = (result.dir / f"steps/0001-count_then_fail/{hook}/step.log").read_text()
        assert "[notes] counting" in log
    # Hook metrics never reach the run totals (V1 rule); neither does a failed attempt's.
    assert result.context is not None and result.context.metrics == {}


def test_a_fake_driver_gets_the_services_too(tmp_path: Path) -> None:
    driver = fake(Notes, {"count": True})
    assert isinstance(driver, Driver)
    root = settings_project(tmp_path, binding="")
    path = feature(root, COUNT)
    result = run_flow(path, drivers={"notes": driver}, root=root)
    assert result.status == "passed", result.explain()
    assert result.context is not None and result.context.metrics == {"notes": 1, "driver_calls": 1}
    assert driver.project_root == root.resolve() and driver.log is not None
    assert driver.metrics is not None
