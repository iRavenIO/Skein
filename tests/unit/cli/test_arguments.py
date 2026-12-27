"""The arguments of each command, and what `skein` alone says."""

import argparse
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from skein import Skein
from skein.cli import controls, listing, main
from skein.cli.arguments import FIRST, GROUPS, SENTENCES, TOLD, parser_of
from skein.cli.common import run_inputs
from skein.look.screen import set_color


@pytest.fixture(autouse=True)
def _color() -> Iterator[None]:
    yield
    set_color("auto")


def commands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """The commands of a parser, and those below them."""
    found: dict[str, argparse.ArgumentParser] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                found[name] = sub
                found.update({f"{name} {key}": one for key, one in commands(sub).items()})
    return found


COMMANDS = commands(parser_of(lambda names: {}))


@pytest.mark.parametrize("name", COMMANDS)
def test_a_command_and_all_that_it_takes_have_a_sentence(name: str) -> None:
    command = COMMANDS[name]
    assert command.description and command.description.endswith(".")
    for action in command._actions:
        nested = isinstance(action, argparse._SubParsersAction)
        assert nested or action.help, f"{name}: {action.dest} has no help"


def test_every_sentence_belongs_to_a_command() -> None:
    assert set(SENTENCES) == {name for name in COMMANDS if " " not in name}


def test_skein_alone_says_what_to_do_first(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    shown = capsys.readouterr()
    assert shown.out == ""
    lines = shown.err.splitlines()
    assert lines[0] == "Skein runs the steps of a flow file and keeps what each step gave."
    assert lines[-1] == "All commands: skein --help"
    assert 3 <= len(FIRST) <= 4
    for command, what in FIRST:
        assert command.split()[1] in COMMANDS
        assert any(re.fullmatch(rf"  {command} +{what}", line) for line in lines)


def test_skein_alone_in_colour(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--color", "always"]) == 2
    assert "\x1b[1mskein check\x1b[0m" in capsys.readouterr().err


def test_the_headings_of_a_help_have_a_colour(capsys: pytest.CaptureFixture[str]) -> None:
    for choice, shown in (("always", "\x1b[1musage:\x1b[0m skein "), ("never", "usage: skein ")):
        with pytest.raises(SystemExit) as end:
            main(["--color", choice, "--help"])
        assert end.value.code == 0
        assert capsys.readouterr().out.startswith(shown)


def test_every_command_of_skein_is_in_one_group_of_the_help() -> None:
    named = [name for _, commands in GROUPS for name in commands]
    assert sorted(named) == sorted(name for name in COMMANDS if " " not in name)


def test_a_group_has_no_sentence_that_needs_two_lines_and_no_option_that_is_gone() -> None:
    assert all(len(text) <= 62 for _, commands in GROUPS for text in commands.values())
    options = {name for one in COMMANDS.values() for name in one._option_string_actions}
    assert set(TOLD) <= options


def test_an_input_file_that_is_no_text_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "data").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(SystemExit) as ended:
        run_inputs([f"x=@{tmp_path / 'data'}"], argparse.ArgumentParser())
    assert ended.value.code == 2
    assert "--input x: cannot read" in capsys.readouterr().err


def test_docs_into_a_file_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(listing, "build_pages", lambda folders: {"a.md": "text\n"})
    (tmp_path / "out").write_text("")
    assert listing.docs(["package"], str(tmp_path / "out"), False) == 2
    assert "skein docs:" in capsys.readouterr().err


def test_an_export_that_cannot_be_written_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Refusing:
        def show(self, run_id: str) -> Any:
            return SimpleNamespace(data={"status": "passed"})

        def export(self, run_id: str, folder: Path) -> list[Path]:
            raise PermissionError("no permission")

    assert controls.export_passed(cast(Skein, Refusing()), "a-run", Path("out")) == 2
    assert "no permission" in capsys.readouterr().err
