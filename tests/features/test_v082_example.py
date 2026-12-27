"""`examples/remote_store`: a run in a store, with its engine here and as a job."""

import shutil
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.testing.stores import MemoryStore

pytestmark = pytest.mark.own_executor  # where a line runs is what the example shows

EXAMPLE = Path(__file__).parents[2] / "examples/remote_store"
RUN = ["run", "flows/count-words.skein", "--input", "text=data/poem.txt"]
REPORT = "10 words. The longest line:\n\n> A flow began on one machine\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    MemoryStore.roots.pop("memory://example", None)
    project = tmp_path / "remote_store"
    skip = shutil.ignore_patterns(".runs", ".logs", "logs", "out", "__pycache__")
    shutil.copytree(EXAMPLE, project, ignore=skip)
    monkeypatch.chdir(project)
    return project


def test_the_example_has_no_problem() -> None:
    assert Skein(EXAMPLE).check_all(strict=True) == ([], [])


@pytest.mark.parametrize("more", [[], ["--on", "far", "--wait"]], ids=["here", "job"])
def test_the_commands_of_the_readme(
    root: Path, capsys: pytest.CaptureFixture[str], more: list[str]
) -> None:
    assert main(["plan", *RUN[1:]]) == 0
    assert "poem.txt" in capsys.readouterr().out
    assert main([*RUN, *more]) == 0
    assert main(["show", "last"]) == 0
    assert "words" in capsys.readouterr().out
    assert main(["export", "last", "out"]) == 0
    assert (root / "out/report.md").read_text() == REPORT
