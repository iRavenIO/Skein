from pathlib import Path

import pytest

from skein.cli import main

STEP = '''from skein import Result, then


@then("work")
def work(ctx):
    """Work."""
    return Result(0)
'''


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEP)
    (tmp_path / "flows").mkdir()
    (tmp_path / "flows/good.skein").write_text("FLOW: Good\n  THEN work\n")
    (tmp_path / "flows/bad.skein").write_text("FLOW: Bad\n  THEN play\n")
    (tmp_path / "skein.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_check_takes_one_feature_file(project: Path) -> None:
    assert main(["check", "flows/good.skein"]) == 0


def test_check_of_a_line_that_matches_no_step(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["check", "flows/bad.skein"]) == 2
    assert "bad.skein:2" in capsys.readouterr().err


def test_check_without_a_path_checks_every_feature(project: Path) -> None:
    assert main(["check"]) == 2
