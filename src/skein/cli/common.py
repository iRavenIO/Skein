"""Helpers every command of the CLI uses."""

import argparse
import os
import re
import shlex
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

from skein import look
from skein.look.command import arguments, found_root
from skein.look.failures import near, only
from skein.look.say import ended
from skein.model.plan import Problem

FULL = re.compile(r"\d{8}-\d{6}-[0-9a-f]+")  # the whole id of a run


class Listed(Protocol):
    def list_runs(self) -> list[dict[str, Any]]: ...

    def runs_dir(self) -> Path: ...


def run_named(sk: Listed, given: str) -> str:
    """The id of the run that `given` names: the id itself, or its end when one run has it."""
    if given == "last" or FULL.fullmatch(given):
        return given
    known = {run["id"] for run in sk.list_runs()}
    if (folder := sk.runs_dir()).is_dir():  # a damaged run is not listed, and shares an end too
        known |= {one.name for one in folder.iterdir() if FULL.fullmatch(one.name)}
    found = sorted(one for one in known if one.endswith(f"-{given}"))
    if len(found) > 1:
        raise ValueError(f"{len(found)} runs end in {given!r}: {', '.join(found)}")
    return found[0] if found else given


class NoProject(Exception):
    """The folder of the command is not a project. The command ends with exit status 2."""


SEVERITY = (0, 5, 3, 1, 2, 4)


def most_severe(first: int, second: int) -> int:
    """The exit status that says more about several runs (docs/11 · Exit statuses)."""
    return max(first, second, key=lambda s: SEVERITY.index(s) if s in SEVERITY else len(SEVERITY))


def absolute(path: str | Path) -> Path:
    """A path of the command line, from the current folder; links are not followed."""
    return Path(os.path.abspath(path))


def _root(path: str | None, given: str | None = None) -> Path:
    """The project root: `--root` when it is given, else the nearest folder with a
    `skein.toml` above the path as given (docs/11). Links are not followed, so a linked
    `flows/` belongs to the project it is linked in."""
    if given is not None:
        root = absolute(given)
        if not (root / "skein.toml").is_file():
            raise NoProject(f"skein: --root {given}: no skein.toml in this folder")
        return root
    start = absolute(path or ".")
    if not start.is_dir():
        start = start.parent
    found = next((p for p in (start, *start.parents) if (p / "skein.toml").is_file()), Path.cwd())
    if path is not None and found != _root(None):
        found_root(near(str(found)))
    return found


def _problems(problems: Sequence[Problem], word: str = "failed") -> None:
    """Each in three lines on the error stream; `word` is `warning` when the command goes on."""
    if look.err().person and any(_no_project(problem) for problem in problems):
        look.failure(  # the other problems have this one cause
            "no skein.toml here or above",
            "A project is a folder with a skein.toml.",
            "Go to the folder of the project, or name it with --root.",
        )
        return
    look.problems(problems, word)


def _no_project(problem: Problem) -> bool:
    message = problem.message
    return problem.code == "C001" and "skein.toml: [Errno 2]" in message


def stopped_by(problems: Sequence[Problem], warnings: Sequence[Problem] = ()) -> None:
    """The problems that stopped the command, and for a person how it ended: how many there
    are, in how many files."""
    _problems(warnings, "warning")
    if len(problems) == 1 and not warnings and look.err().person:
        if _no_project(problems[0]):
            _problems(problems)
        else:
            only(problems[0])
        return
    _problems(problems)
    if not problems or not look.out().person or any(map(_no_project, problems)):
        return
    files = len({found.location.file for found in problems if found.location})
    text = _count(len(problems), "problem") + (f" in {_count(files, 'file')}" if files else "")
    if warnings:
        text += f", {_count(len(warnings), 'warning')}"
    ended(look.out(), "failed", text)


def changed(count: int, left: int = 0) -> None:
    """How a command ended that wrote a row for each change; `left` is what it could not change.
    Only for a person: a program has the rows and the exit status."""
    if look.out().person and count + left:
        text = _count(count, "change")
        text += f", {_count(left, 'line')} to change by hand" if left else ""
        ended(look.out(), "failed" if left else "ok", text)


def _count(number: int, name: str) -> str:
    return f"{number} {name}{'' if number == 1 else 's'}"


def run_inputs(items: Sequence[str], parser: argparse.ArgumentParser) -> dict[str, Any]:
    """`k=v` gives the text v; `k=@file` gives the text of the file. Binding converts types."""
    inputs: dict[str, Any] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            parser.error("--input must be name=value or name=@file")
        if value.startswith("@"):
            try:
                value = Path(value[1:]).read_text(encoding="utf-8").removesuffix("\n")
            except (OSError, UnicodeError) as error:
                parser.error(f"--input {key}: cannot read {value[1:]}: {error}")
        inputs[key] = value
    return inputs


MISSING_INPUT = "Run it with --input "


def with_commands(problems: Sequence[Problem]) -> Sequence[Problem]:
    """For a person a missing input gives the command that was given, with the inputs that it has
    and those that it needs. A value that was given may be a secret, so none is written again."""
    wanted = [p.hint for p in problems if p.hint and p.hint.startswith(MISSING_INPUT)]
    words = arguments()
    if not wanted or not words or not look.err().person:
        return problems
    said, expected = ["skein"], False
    for word in words:
        flag, sep, rest = word.partition("=")
        option = len(flag) > 2 and "--input".startswith(flag)  # `--inp` is `--input` too
        if expected:
            said.append(_input_again(word))
        elif option and sep:
            said.append(f"{flag}={_input_again(rest)}")
        else:
            said.append(shlex.quote(word))
        expected = option and not sep
    for hint in wanted:
        said += ["--input", hint.removeprefix(MISSING_INPUT).rstrip(".")]
    do = f"Run it with: {' '.join(said)}"
    return [replace(p, hint=do) if p.hint in wanted else p for p in problems]


def _input_again(item: str) -> str:
    """`name=<value>`; `name=@file` names a file, so it stays, in quotes: no path is shortened."""
    name, _, value = item.partition("=")
    if not value.startswith("@"):
        return f"{shlex.quote(name)}=<value>"
    quoted = item.replace("'", "'\"'\"'")
    return f"'{quoted}'"
