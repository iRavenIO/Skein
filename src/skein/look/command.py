"""A command of `skein` as the person who reads it can run it: with `uv run` when the command in
hand was started so, and with the project and the env file that it was given. A job of a CI keeps
the plain words."""

from __future__ import annotations

import os
import shlex
from collections.abc import Mapping, Sequence

UV = "UV_RUN_RECURSION_DEPTH"  # `uv run` sets it for what it starts
# Which commands of Skein take `--root`, and which of those take `--env` too.
ROOT = frozenset(
    {
        "cache",
        "catalog",
        "check",
        "config",
        "describe",
        "export",
        "list",
        "migrate",
        "once",
        "part",
        "plan",
        "rerun",
        "resume",
        "run",
        "runs",
        "scope",
        "show",
        "step",
    }
)
ENV = frozenset({"check", "config", "part", "plan", "rerun", "resume", "run", "scope", "step"})
_given: dict[str, str] = {}
_arguments: list[str] = []


def in_ci(environ: Mapping[str, str]) -> bool:
    return environ.get("CI", "").lower() not in ("", "0", "false")


def started(root: str | None = None, env: str | None = None, arguments: Sequence[str] = ()) -> None:
    """What the command in hand was given with `--root` and `--env`, and all its arguments."""
    _given.clear()
    _given.update({name: value for name, value in (("--root", root), ("--env", env)) if value})
    _arguments[:] = arguments


def found_root(root: str) -> None:
    """The project was found from a path of the command, and it is not the one of the current
    folder: the next command needs to be told."""
    _given.setdefault("--root", root)


def arguments() -> list[str]:
    return list(_arguments)


def command(text: str) -> str:
    """`skein show last` as `uv run skein show last --root play`. A text that does not begin with
    `skein` is as it is, and so is what already has a word of it."""
    head, _, rest = text.partition(" ")
    if head != "skein" or in_ci(os.environ):
        return text
    name = rest.partition(" ")[0]
    words = text.split()
    if "--help" not in words:
        for option, takes in (("--root", ROOT), ("--env", ENV)):
            given = any(word == option or word.startswith(f"{option}=") for word in words)
            if option not in _given or name not in takes or given:
                continue
            added = f"{option} {shlex.quote(_given[option])}"
            if name == "once":  # `once` takes it before `list`, `done` and `forget`
                text = text.replace("skein once", f"skein once {added}", 1)
            else:
                text += f" {added}"
    return f"uv run {text}" if UV in os.environ else text
