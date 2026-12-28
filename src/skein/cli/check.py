"""The JSON of `check` and `plan`, and `skein scope`: what an editor asks (docs/11)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from functools import cache
from pathlib import Path
from typing import Any

from skein import look
from skein.api import Skein
from skein.api.texts import flow_path, same_file
from skein.cli import views
from skein.cli.common import absolute
from skein.look.screen import emit, json_text
from skein.model.plan import Problem
from skein.model.serialize import to_json


def problems_object(
    problems: Sequence[Problem],
    warnings: Sequence[Problem],
    ok: bool,
    text: tuple[Path, bytes] | None = None,
) -> dict[str, Any]:
    """The one object `check --json` and `plan --json` print."""
    return {
        "ok": ok,
        "problems": [
            *(_problem(item, "error", text) for item in problems),
            *(_problem(item, "warning", text) for item in warnings),
        ],
    }


def _problem(
    problem: Problem, severity: str, text: tuple[Path, bytes] | None = None
) -> dict[str, Any]:
    at = problem.location
    end = max(at.column, _width(at.file, at.line, text) + 1) if at else None
    return {
        "code": problem.code,
        "severity": severity,
        "message": problem.message,
        "hint": problem.hint,
        "file": at.file if at else None,
        "line": at.line if at else None,
        "column": at.column if at else None,
        "end_line": at.line if at else None,
        "end_column": end,
    }


def _width(file: str, line: int, text: tuple[Path, bytes] | None) -> int:
    """The length of the line without the spaces at its end; 0 when it cannot be read."""
    if text is not None and same_file(Path(file), text[0]):
        lines = text[1].decode("utf-8", "replace").splitlines()
    else:
        lines = _lines(file)
    return len(lines[line - 1].rstrip()) if 0 < line <= len(lines) else 0


@cache
def _lines(file: str) -> list[str]:
    try:
        return Path(file).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []


def print_problems(
    problems: Sequence[Problem],
    warnings: Sequence[Problem],
    ok: bool,
    text: tuple[Path, bytes] | None = None,
) -> None:
    _lines.cache_clear()
    found = problems_object(problems, warnings, ok, text)
    print(json_text(found, indent=2, ensure_ascii=False))


def given_text(sk: Skein, flow: str, parser: argparse.ArgumentParser) -> tuple[Path, bytes]:
    """The flow of `--text`, and what it holds: the whole input."""
    try:
        path = flow_path(sk.root, absolute(flow))
    except ValueError as error:
        parser.error(f"--text: {error}")
    return path, sys.stdin.buffer.read()


def position(text: str) -> tuple[int, int]:
    """`<line>` or `<line>:<column>`, both from 1. Raises `ValueError` for anything else."""
    line, _, column = text.partition(":")
    found = int(line), int(column) if column else 1
    if min(found) < 1:
        raise ValueError(text)
    return found


def scope(
    sk: Skein, feature: str, line: int, column: int, as_json: bool, text: bytes | None = None
) -> None:
    found = sk.scope_at(absolute(feature), line, column, text=text)
    if as_json:
        print(json_text(to_json(found), indent=2, ensure_ascii=False))
        return
    if look.out().person:
        views.scope(found)
        return
    for given in found.needs:
        emit(f"{{{given}}}: input of the scenario")
    for name in found.names:
        mark = "" if name.always else "?"
        for output, kind in name.outputs.items():
            emit(f"{{{name.name}.{output}{mark}}}: {kind}")
        for code in name.codes:
            emit(f"[{code}]: code of {name.name}")
    for variable in found.loop_variables:
        emit(f"{{{variable.name}}}: PER variable")
        for field in variable.fields or ():
            emit(f"{{{variable.name}.{field}}}")
    for item in found.inputs:
        emit(f"{{input.{item}}}")
    for key in found.config:
        emit(f"{{config.{key.name}}}: {key.type}")
    for scenario in found.scenarios:
        emit(f"[{scenario.name}]" + (": outline" if scenario.outline else ""))
    if found.partial_from is not None:
        emit(f"not read from line {found.partial_from}: it has a syntax error")
