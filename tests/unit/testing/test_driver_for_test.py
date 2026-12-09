"""T12.7: driver_for_test builds an implementation with its services set."""

from pathlib import Path
from typing import cast

import pytest

from skein.testing import driver_for_test
from skein.testing.driver import CollectedLog
from skein.worker.context import Metrics
from tests.support.drivers import SECRET, NotesImpl

TOKEN = {"SKEIN_DRIVERS__NOTES__TOKEN": "tkn-0000"}


def config_of(driver: NotesImpl) -> NotesImpl.Config:
    config = driver.config
    assert isinstance(config, NotesImpl.Config)
    return config


def test_settings_environment_and_defaults_make_the_config(tmp_path: Path) -> None:
    driver = driver_for_test(
        NotesImpl,
        tmp_path,
        settings={"url": "https://x", "retry": {"max": 5}},
        environ={"SKEIN_DRIVERS__NOTES__TOKEN": SECRET},
    )
    config = config_of(driver)
    assert (config.url, config.timeout_s, config.retry.max) == ("https://x", 30.0, 5)
    assert config.token == SECRET


def test_dotted_setting_names_work_too(tmp_path: Path) -> None:
    driver = driver_for_test(
        NotesImpl, tmp_path, settings={"url": "u", "retry.max": 7}, environ=TOKEN
    )
    assert config_of(driver).retry.max == 7


def test_the_environment_fills_what_settings_leave_out(tmp_path: Path) -> None:
    driver = driver_for_test(
        NotesImpl, tmp_path, environ={**TOKEN, "SKEIN_DRIVERS__NOTES__URL": "https://env"}
    )
    assert config_of(driver).url == "https://env"


def test_a_missing_setting_raises_value_error_naming_it(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="drivers.notes.url") as error:
        driver_for_test(NotesImpl, tmp_path, environ=TOKEN)
    assert "SKEIN_DRIVERS__NOTES__URL" in str(error.value)


def test_a_secret_in_settings_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="secret"):
        driver_for_test(NotesImpl, tmp_path, settings={"url": "u", "token": "tkn-0000"})


def test_the_services_are_set(tmp_path: Path) -> None:
    driver = driver_for_test(NotesImpl, tmp_path, settings={"url": "u"}, environ=TOKEN)
    assert driver.project_root == tmp_path and driver.store is not None
    assert driver.store.root == tmp_path / ".state"
    assert driver.count(4) is False  # no skein.toml in tmp_path
    assert driver.metrics is not None and driver.log is not None
    assert cast(Metrics, driver.metrics).values == {"notes": 4}
    records = cast(CollectedLog, driver.log).records
    assert [(r["level"], r["message"], r["fields"]) for r in records] == [
        ("info", "counting 4 notes", {"notes": 4})
    ]


def test_each_driver_gets_a_fresh_log_and_metrics(tmp_path: Path) -> None:
    first = driver_for_test(NotesImpl, tmp_path, settings={"url": "u"}, environ=TOKEN)
    second = driver_for_test(NotesImpl, tmp_path, settings={"url": "u"}, environ=TOKEN)
    first.count(1)
    assert cast(Metrics, second.metrics).values == {}
    assert cast(CollectedLog, second.log).records == []


def test_a_driver_without_config_needs_no_settings(tmp_path: Path) -> None:
    from skein_sample.drivers import GitLab

    driver = driver_for_test(GitLab, tmp_path)
    assert driver.config is None and driver.project_root == tmp_path
