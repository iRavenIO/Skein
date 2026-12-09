"""Stage 12, T12.7: the testing helpers: settings=, Run.log, services on fakes."""

from pathlib import Path

import pytest

from skein import Driver
from skein.testing import fake, run_feature
from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    Notes,
    clean_environment,
    settings_project,
)
from tests.support.runlog import BASE_FIELDS

COUNT = "\n  Scenario: Main\n    Then count the notes 5\n"


def test_settings_given_to_run_feature_act_as_yaml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    monkeypatch.setenv("SKEIN_DRIVERS__NOTES__TOKEN", "tkn-0000")
    body = "\n  Scenario: Main\n    Then describe the notes hi\n"
    result = run_feature(
        feature(root, body),
        root=root,
        settings={"drivers.notes.url": "https://given", "drivers.notes.retry.max": 9},
    )
    assert result.status == "passed", result.explain()
    assert result.outputs("describe_the_notes")["url"] == "https://given"
    assert result.outputs("describe_the_notes")["retries"] == 9


def test_without_settings_the_missing_one_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    monkeypatch.setenv("SKEIN_DRIVERS__NOTES__TOKEN", "tkn-0000")
    result = run_feature(feature(root, COUNT), root=root)
    assert [p.code for p in result.problems] == ["C003"]


def test_run_log_is_the_list_of_run_log_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    monkeypatch.setenv("SKEIN_DRIVERS__NOTES__TOKEN", "tkn-0000")
    result = run_feature(feature(root, COUNT), root=root, settings={"drivers.notes.url": "u"})
    assert result.status == "passed", result.explain()
    events = [r["event"] or r["source"] for r in result.log]
    assert events == ["run.started", "step.started", "driver", "step.finished", "run.finished"]
    assert all(set(r) == BASE_FIELDS for r in result.log)


def test_a_run_that_never_started_has_an_empty_log(tmp_path: Path) -> None:
    root = settings_project(tmp_path)
    result = run_feature(feature(root, COUNT), root=root)
    assert result.status == "invalid" and result.log == []


def test_fake_drivers_get_the_services(tmp_path: Path) -> None:
    driver = fake(Notes, {"count": True})
    assert isinstance(driver, Driver)
    root = settings_project(tmp_path, binding="")
    result = run_feature(feature(root, COUNT), drivers={"notes": driver}, root=root)
    assert result.status == "passed", result.explain()
    assert driver.log is not None and driver.metrics is not None and driver.project_root
    assert [r["source"] for r in result.log if r["source"] == "driver"] == []  # fakes do not log
