from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.sdk.loading import shared_step_files

HELLO = '''from skein import then
{line}


@then("say hello")
def hello(ctx):
    """Say hello."""
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for folder in ("steps", "more/steps", "flows"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "steps/b.py").write_text("X = 1\n")
    (tmp_path / "steps/_b.py").write_text("X = 1\n")
    (tmp_path / "more/steps/c.py").write_text("X = 1\n")
    (tmp_path / "skein.toml").write_text('[use]\nsteps = ["steps/", "more/steps/"]\n')
    (tmp_path / "flows/f.skein").write_text("FLOW: F\n  THEN say hello\n")
    return tmp_path


def found(root: Path, line: str) -> list[str]:
    (root / "steps/a.py").write_text(HELLO.format(line=line))
    folders = [root / "steps", root / "more/steps"]
    return [problem.code for problem in shared_step_files(folders, root)]


@pytest.mark.parametrize(
    "line",
    [
        "from steps.b import X",
        "from steps import b",
        "import steps.b",
        "import json, steps.b as other",
        "from more.steps.c import X",
        "def f():\n    from steps.b import X\n    return X",
    ],
)
def test_a_step_file_that_imports_another(root: Path, line: str) -> None:
    assert found(root, line) == ["R009"]


@pytest.mark.parametrize(
    "line", ["from steps._b import X", "from steps import _b", "import json", "X = 'steps.b'"]
)
def test_a_helper_module_is_fine(root: Path, line: str) -> None:
    assert found(root, line) == []


def test_a_file_that_does_not_parse_has_its_own_problem(root: Path) -> None:
    assert found(root, "def") == []


def test_it_is_a_warning(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "steps/a.py").write_text(HELLO.format(line="from steps.b import X"))
    monkeypatch.chdir(root)
    for arguments in (["check"], ["plan", "flows/f.skein"]):
        assert main(arguments) == 0
        shown = capsys.readouterr().err
        assert "steps/a.py imports the step file steps/b.py" in shown
        assert shown.count("loaded twice") == 1 and "steps/_<name>.py" in shown
    (warning,) = Skein(root).plan("flows/f.skein").warnings
    assert warning.location is not None and warning.location.line == 2
