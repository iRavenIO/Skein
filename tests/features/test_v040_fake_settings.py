"""A fake needs nothing of the driver it replaces: no contract in `skein.toml`, no key and
no settings file, also when `flows/` of a test root is a link."""

from pathlib import Path
from typing import Any

import pytest

from skein.cli import main
from skein.testing import fake, run_flow
from tests.support.keyed_model import VARIABLE, keyed_project


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(VARIABLE, raising=False)
    return keyed_project(tmp_path / "project")


def test_row_80_the_fake_test(project: Path, tmp_path: Path) -> None:
    root = tmp_path / "test"
    (root / "config/drivers").mkdir(parents=True)
    for name in ("flows", "steps", "drivers.py", "answers.yaml"):
        (root / name).symlink_to(project / name)
    (root / "skein.toml").write_text((project / "skein.toml").read_text())
    (root / "config/drivers/model.yaml").write_text("model: x\n")
    command = ["run", str(root / "flows/f.skein"), "--driver", "model=fake:answers.yaml"]
    assert main(command) == 0
    assert list(root.glob(".runs/*/run.json"))


def test_a_settings_file_that_is_wrong_is_not_read(project: Path) -> None:
    (project / "config/drivers/model.yaml").write_text("unknown: 1\n")
    command = ["run", str(project / "flows/f.skein"), "--driver", "model=fake:answers.yaml"]
    assert main(command) == 0


def test_a_fake_object_needs_no_settings(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from skein.sdk.loading import load_symbol

    monkeypatch.chdir(project)
    model: Any = load_symbol("drivers:Model", project)
    result = run_flow("flows/f.skein", drivers={"model": fake(model, {"ask": "because"})})
    assert result.status == "passed", result.explain()
