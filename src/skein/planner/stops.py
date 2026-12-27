"""Stops and line hashes (docs/21 · Stops, docs/21 · `skein rerun`).

A stop names one line the engine executes: a step line or a `RUN` line, by the number of
the line it starts on or by its key. The planner resolves it against a plan before
anything runs. The line hash says whether a line is still the line an old run executed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

from skein.language.lexer import lex
from skein.model.feature import Line, Location, Per
from skein.model.plan import BoundLine, Plan, Problem, executes
from skein.model.serialize import to_json

STOP_UNKNOWN = "P033"
STOP_NOT_EXECUTED = "P034"

_CONTROL_NAMES = {"GoTo": "a GO line", "Return": "a RETURN line", "Fail": "a FAIL line"}


def line_hash(bound: BoundLine, per: Per | None = None) -> str:
    """SHA-256 of the canonical JSON of the line's keyword, its text with its continuation
    lines, its step id and its bindings. Locations are left out, so a line keeps its hash
    when lines above it move; the line number is checked on its own. The `RUN` line of an
    outline also has the `PER` line, which says what its passes get; how many of them run at
    the same time changes no result."""
    line = bound.line
    data = {
        "keyword": line.keyword,
        "text": line.text,
        "continuation": _without_locations(to_json(line.sublines)),
        "step": bound.step_id,
        "bindings": _without_locations(to_json(bound.params)),
    }
    if per is not None:
        data["per"] = _without_locations(to_json(replace(per, parallel=None)))
    if bound.scenario_once is not None:
        data["scenario_once"] = to_json(bound.scenario_once)
    if (instead := bound.otherwise) is not None:  # its sentence is in the sub-lines
        data["otherwise"] = {
            "step": instead.step_id,
            "bindings": _without_locations(to_json(instead.params)),
        }
    if (instead := bound.scenario_otherwise) is not None:
        data["scenario_otherwise"] = {
            "text": instead.line.text,
            "continuation": _without_locations(to_json(instead.line.sublines)),
            "step": instead.step_id,
            "bindings": _without_locations(to_json(instead.params)),
        }
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _without_locations(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _without_locations(v) for k, v in data.items() if k != "location"}
    if isinstance(data, list):
        return [_without_locations(v) for v in data]
    return data


def resolve_stop(
    plan: Plan, text: str, source: str | None = None
) -> tuple[int, str | None] | Problem:
    """The line number and the key (or None) of the line a stop names, or `P033`/`P034`.
    `source` is the text of the flow file the plan was made from; with it, any line of
    a step (its `AS`, `ON`, doc string or table lines) names the step, and a blank line,
    a comment or a tag line is `P034`. Without it, only the first line of a line and its
    `ON` lines are known."""
    wanted = text.strip()
    file = plan.feature.location.file
    found: BoundLine | Problem
    if wanted.isascii() and wanted.isdecimal():
        found = _by_number(plan, int(wanted), source)
    else:
        keyed = next((b for b in plan.lines if b.key is not None and b.key == wanted), None)
        if keyed is None:
            return _unknown(plan, f"no line has the key {wanted!r}", Location(file, 1))
        found = keyed
    if isinstance(found, Problem):
        return found
    if not executes(plan, found):
        return _not_executed(found.line.location, _what(plan, found.line))
    return found.line.location.line, found.key


def _by_number(plan: Plan, number: int, source: str | None) -> BoundLine | Problem:
    file = plan.feature.location.file
    at = Location(file, number)
    starts = {bound.line.location.line: bound for bound in plan.lines}
    if number in starts:
        return starts[number]
    for bound in plan.lines:
        if any(route.location.line == number for route in bound.line.sublines.routes):
            return bound
        if bound.otherwise is not None and bound.otherwise.line.location.line == number:
            return bound
    headers = _headers(plan)
    if number in headers:
        return _not_executed(at, headers[number])
    if source is None:
        return _unknown(plan, f"no line starts on line {number}", at)
    return _by_source(plan, number, source, starts, headers)


def _by_source(
    plan: Plan,
    number: int,
    source: str,
    starts: dict[int, BoundLine],
    headers: dict[int, str],
) -> BoundLine | Problem:
    at = Location(plan.feature.location.file, number)
    raw_lines, _ = lex(source, plan.feature.location.file)
    physical = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if number < 1 or number > len(physical) or (number == len(physical) and not physical[-1]):
        return _unknown(plan, f"the flow has no line {number}", at)
    first: int | None = None
    for raw in raw_lines:
        start = raw.location.line
        end = start
        if raw.kind == "doc":
            body = raw.text.count("\n") + 1 if raw.text else 0
            end = start + body + 1
        if start <= number <= end:
            first = start
            break
    if first is None:
        return _not_executed(at, "a comment or a blank line")
    before = [line for line in (*starts, *headers) if line <= first]
    owner = max(before, default=None)
    if owner is None or owner in headers:
        return _not_executed(at, "part of a header")
    return starts[owner]


def _headers(plan: Plan) -> dict[int, str]:
    """The lines that start a part of the flow without being executed."""
    feature = plan.feature
    found = {feature.location.line: "a FLOW: header"}
    if feature.background.location is not None:
        found[feature.background.location.line] = "a BACKGROUND header"
    for scenario in feature.scenarios:
        found[scenario.location.line] = "a SCENARIO header"
        if scenario.per is not None and scenario.per.location is not None:
            found[scenario.per.location.line] = "a PER line"
        if scenario.otherwise is not None:
            found[scenario.otherwise.location.line] = "the OTHERWISE of a scenario"
    return found


def _what(plan: Plan, line: Line) -> str:
    if line in plan.feature.background.watch_lines:
        return "a watch line of the Background"
    return _CONTROL_NAMES.get(type(line.control).__name__, "a line that is not executed")


def _unknown(plan: Plan, message: str, at: Location) -> Problem:
    keys = sorted({bound.key for bound in plan.lines if bound.key is not None})
    listed = ", ".join(keys) if keys else "none"
    return Problem(
        STOP_UNKNOWN,
        f"the stop matches no line: {message}",
        at,
        f"Give the number of a step or RUN line, or a key. The keys of the flow: {listed}.",
    )


def _not_executed(at: Location, what: str) -> Problem:
    return Problem(
        STOP_NOT_EXECUTED,
        f"line {at.line} is {what}; the engine does not execute it, so it cannot be a stop",
        at,
        "Give the number or the key of a step line or a RUN line.",
    )
