"""The project is found from the path as given: links are not followed."""

import os
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

DRIVERS = '''from skein import Driver, Settings, capability, setting


class Counter(Driver):
    """Counts."""

    class Config(Settings):
        start: int = setting(1, doc="The first number.")

    @capability(read_only=True)
    def next(self) -> int:
        """The next number."""
        return self.config.start
'''

STEPS = '''from skein import Result, then


@then("count", drivers={"counter": ["next"]}, outputs={"n": int})
def count(ctx):
    """Count."""
    return Result(0, outputs={"n": ctx.drivers.counter.next()})
'''

CONFIG = '[drivers.counter]\nuse = "drivers:Counter"\n'


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path]:
    """A real project whose setting is wrong, and a test root that links its files."""
    real, test = tmp_path / "real", tmp_path / "test"
    for folder in ("flows", "steps", "config/drivers"):
        (real / folder).mkdir(parents=True)
    (real / "flows/f.skein").write_text("FLOW: Count\n  THEN count\n    AS [c]\n")
    (real / "steps/s.py").write_text(STEPS)
    (real / "drivers.py").write_text(DRIVERS)
    (real / "skein.toml").write_text(CONFIG)
    (real / "config/drivers/counter.yaml").write_text("start: not-a-number\n")
    test.mkdir()
    (test / "skein.toml").write_text(CONFIG)
    for name in ("flows", "steps", "drivers.py"):
        (test / name).symlink_to(real / name)
    return real, test


def runs(root: Path) -> list[Path]:
    return list(root.glob(".runs/*/run.json"))


def test_row_77_a_linked_features_folder_belongs_to_the_root_it_is_linked_in(
    roots: tuple[Path, Path],
) -> None:
    real, test = roots
    assert main(["run", str(real / "flows/f.skein")]) == 2  # its own setting is wrong
    assert main(["run", str(test / "flows/f.skein")]) == 0
    assert runs(test) and not runs(real)


def test_root_names_the_project(roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    real, test = roots
    monkeypatch.chdir(real)
    assert main(["run", "flows/f.skein", "--root", str(test)]) == 0
    assert runs(test) and not runs(real)


def test_a_relative_path_is_of_the_current_folder(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, test = roots
    monkeypatch.chdir(test)
    assert main(["check", "flows"]) == 0
    assert main(["run", "flows/f.skein"]) == 0


def test_the_api_keeps_the_root_as_given(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "real/skein.toml").write_text("")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert Skein(tmp_path / "link").root == Path(os.path.abspath(tmp_path / "link"))


def test_a_root_without_skein_toml(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["run", "f.skein", "--root", str(empty)]) == 2
    assert "skein.toml" in capsys.readouterr().err
