"""Settings are needed only where a run can reach."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from tests.support.keyed_model import VARIABLE, keyed_project

RUN = ["run", "flows/f.skein"]


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.chdir(keyed_project(tmp_path))
    return tmp_path


def test_row_79_a_run_that_stops_before_the_model_needs_no_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*RUN, "--to", "question"]) == 3
    capsys.readouterr()
    assert main(["resume", "last"]) == 2  # what is left needs the key
    assert VARIABLE in capsys.readouterr().err
    monkeypatch.setenv(VARIABLE, "k-123456")
    assert main(["resume", "last"]) == 0


def test_a_run_that_reaches_the_model_needs_it(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(RUN) == 2
    assert VARIABLE in capsys.readouterr().err
    assert Skein(".").list_runs() == []


def test_rerun_needs_the_settings_from_its_line_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(VARIABLE, "k-123456")
    assert main(RUN) == 0
    monkeypatch.delenv(VARIABLE)
    assert main(["rerun", "last", "--from", "question", "--to", "question"]) == 3
    assert main(["rerun", "last", "--from", "question"]) == 2
    assert VARIABLE in capsys.readouterr().err


@pytest.mark.parametrize("command", ["check", "plan"])
def test_a_missing_secret_is_a_warning(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = [command] if command == "check" else [command, "flows/f.skein"]
    assert main(arguments) == 0
    printed = capsys.readouterr()
    assert "drivers.model.api_key is required and has no value" in printed.err
    assert "api_key" not in printed.out


def test_another_missing_setting_stays_a_problem(capsys: pytest.CaptureFixture[str]) -> None:
    Path("config/drivers/model.yaml").write_text("")
    assert main(["check"]) == 2
    assert "drivers.model.model is required and has no value" in capsys.readouterr().err
