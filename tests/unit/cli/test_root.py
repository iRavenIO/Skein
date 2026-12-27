from pathlib import Path

import pytest

from skein.cli import main

COMMANDS = [
    ["resume", "last"],
    ["rerun", "last", "--from", "2"],
    ["show"],
    ["config"],
    ["cache", "clear"],
    ["runs"],
    ["plan", "f.skein"],
    ["check"],
    ["catalog"],
    ["describe", "x"],
    ["step", "THEN x"],
    ["list", "steps"],
    ["run", "f.skein"],
]


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command[0])
def test_every_project_command_takes_root(
    command: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([*command, "--root", str(tmp_path)]) == 2
    assert capsys.readouterr().err.splitlines() == [
        f"skein: --root {tmp_path}: no skein.toml in this folder",
        "  A project is a folder with a skein.toml.",
        "  Go to the folder of the project, or name it with --root.",
    ]


def test_root_is_used_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    inner = tmp_path / "outer/inner"
    inner.mkdir(parents=True)
    for folder in (inner, inner.parent):
        (folder / "skein.toml").write_text("")
    monkeypatch.chdir(inner)
    assert main(["cache", "clear", "--root", str(inner.parent)]) == 0
    (inner.parent / ".runs/.cache").mkdir(parents=True)
    assert main(["cache", "clear", "--root", ".."]) == 0
    assert "removed" in capsys.readouterr().out
