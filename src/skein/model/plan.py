"""Plan, BoundLine, Binding and Problem."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from skein.model.binding import Binding, Literal, Reference, Table, Template
from skein.model.feature import Feature, Line, Location, Run
from skein.model.serialize import to_json

__all__ = [
    "Binding",
    "BoundLine",
    "Literal",
    "Plan",
    "Problem",
    "Reference",
    "Table",
    "Template",
    "executes",
    "plan_hash",
    "seal",
]


@dataclass(frozen=True)
class Problem:
    """Anything the parser or the planner rejects."""

    code: str
    message: str
    location: Location | None = None
    hint: str | None = None


@dataclass(frozen=True)
class BoundLine:
    """One line of a feature, matched and bound."""

    line: Line
    step_id: str | None
    params: dict[str, Binding] = field(default_factory=dict)
    ref_name: str | None = None
    safe: bool = True
    executor: str | None = None
    drivers: dict[str, str] = field(default_factory=dict)  # driver name -> binding name
    tags: tuple[str, ...] = ()
    settings: dict[str, Any] = field(default_factory=dict)
    not_enforced: tuple[str, ...] = ()
    key: str | None = None  # where the line's outputs are stored in the context
    # docs/21: whether the line is still the line an old run executed (`rerun --from`).
    # Not part of the plan hash: it is derived from the line, and runs made before 0.3.0
    # must keep their plan hash.
    line_hash: str = ""


@dataclass(frozen=True)
class Plan:
    """The checked, resolved form of a feature."""

    feature: Feature
    lines: tuple[BoundLine, ...]
    entry: str
    start: BoundLine | None
    required_inputs: tuple[str, ...]
    hash: str = ""
    sample: int | None = None  # `skein run --sample`


def plan_hash(plan: Plan) -> str:
    """SHA-256 of the canonical JSON of the plan, without the hash itself."""
    data = to_json(dataclasses.replace(plan, hash=""))
    data.pop("hash", None)
    for line in [*data["lines"], data["start"]]:
        if isinstance(line, dict):
            line.pop("line_hash", None)
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def seal(plan: Plan) -> Plan:
    """Return the plan with its hash filled in."""
    return dataclasses.replace(plan, hash=plan_hash(plan))


def executes(plan: Plan, bound: BoundLine) -> bool:
    """Whether the engine executes the line as a line, so a stop can name it (docs/21): a
    step line or a `RUN` line. The watch lines of the Background run as watchers."""
    if bound.line in plan.feature.background.watch_lines:
        return False
    return bound.line.control is None or isinstance(bound.line.control, Run)
