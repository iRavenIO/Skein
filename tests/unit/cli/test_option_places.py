"""An option can stand before, between and after the arguments of every command, on every
version of Python that Skein runs on."""

import argparse
from typing import Any

import pytest

from skein.cli.arguments import parser_of
from skein.look.parser import Parser

PARSER = parser_of(lambda names: {})


def leaves(parser: argparse.ArgumentParser, *words: str) -> dict[str, argparse.ArgumentParser]:
    """The commands that have no commands below them."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            found: dict[str, argparse.ArgumentParser] = {}
            for name, sub in action.choices.items():
                found.update(leaves(sub, *words, name))
            return found
    return {" ".join(words): parser}


COMMANDS = leaves(PARSER)


def word(action: argparse.Action) -> str:
    return str(next(iter(action.choices))) if action.choices else f"a-{action.dest}"


def forms(action: argparse.Action) -> list[list[str]]:
    """The ways to write an option."""
    name = action.option_strings[0]
    if action.nargs == 0:
        return [[name]]
    value = "1" if action.type is int else word(action)
    if action.nargs == "?":  # alone, it would take the argument after it
        return [[f"{name}={value}"]]
    return [[name, value], [f"{name}={value}"]]


def read(words: list[str]) -> dict[str, Any]:
    return vars(PARSER.parse_args(words))


@pytest.mark.parametrize("name", COMMANDS)
def test_an_option_can_stand_in_each_place(name: str) -> None:
    actions = [one for one in COMMANDS[name]._actions if one.dest != "help"]
    options = [one for one in actions if one.option_strings]
    needed = [part for one in options if one.required for part in forms(one)[0]]
    arguments = [
        word(one)
        for one in actions
        if not one.option_strings
        for _ in range(2 if one.nargs in ("*", "+") else 1)
    ]
    least = sum(one.nargs not in ("?", "*") for one in actions if not one.option_strings)
    for count in range(least, len(arguments) + 1):
        given = arguments[:count]
        for option in options:
            for form in forms(option):
                first = read([*name.split(), *needed, *form, *given])
                for place in range(1, count + 1):
                    words = [*name.split(), *needed, *given[:place], *form, *given[place:]]
                    assert read(words) == first, words


@pytest.mark.parametrize(
    ("line", "values"),
    [
        ("show last --json 4", {"run_id": "last", "stop": "4", "json": True}),
        ("show last --pass=2 4", {"stop": "4", "pass_": 2}),
        ("show last --js 4", {"stop": "4", "json": True}),
        ("show last --json -- 4", {"stop": "4", "json": True}),
        ("show last --json -- --log", {"stop": "--log", "log": False}),
        ("show -- last --json", {"stop": "--json", "json": False}),
        ("show last --json -1", {"stop": "-1"}),
        ("show show --json show", {"run_id": "show", "stop": "show"}),
        ("--color never show last --json 4", {"color": "never", "stop": "4"}),
        ("runs summary --json a b", {"action": "summary", "ids": ["a", "b"]}),
        ("runs summary --flow f --flow=g a", {"ids": ["a"], "flow": "g"}),
        ("migrate with --root r folder", {"what": "with", "project": "folder", "root": "r"}),
        ("lint a --json b", {"folder": ["a", "b"], "json": True}),
        ("docs a --out o b", {"folder": ["a", "b"], "out": "o"}),
        ("runs summary a --json b", {"ids": ["a", "b"], "json": True}),
        ("lint a --json -- b", {"folder": ["a", "b"], "json": True}),
        ("lint a --json b -- -c --", {"folder": ["a", "b", "-c", "--"], "json": True}),
        ("part start --input a=1 f --input=b=-2", {"flow": "f", "input": ["a=1", "b=-2"]}),
    ],
)
def test_what_a_line_with_an_option_inside_says(line: str, values: dict[str, Any]) -> None:
    found = read(line.split())
    assert {key: found[key] for key in values} == values


@pytest.mark.parametrize(
    ("line", "refused"),
    [
        ("show last --json 4 5", "5"),
        ("show last 4 --json 5", "5"),
        ("config a --json b", "b"),
        ("resume a --force b", "b"),
        ("lint a --nope b", "--nope b"),
        ("runs summary a --json b --nope", "b --nope"),
    ],
)
def test_a_word_that_no_command_takes_is_refused(
    line: str, refused: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as end:
        read(line.split())
    assert end.value.code == 2
    shown = capsys.readouterr().err
    assert shown.startswith(f"skein: error: unrecognized arguments: {refused}\n")


def test_a_word_after_an_option_is_read_like_the_others(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = Parser(prog="skein")
    parser.add_argument("numbers", nargs="+", type=int, choices=(1, 2))
    parser.add_argument("--flag", action="store_true")
    assert parser.parse_args(["1", "--flag", "2"]).numbers == [1, 2]
    for word in ("3", "x"):
        with pytest.raises(SystemExit) as end:
            parser.parse_args(["1", "--flag", word])
        assert end.value.code == 2
        assert capsys.readouterr().err.startswith("skein: error: argument numbers: invalid ")
