"""Plan, BoundLine, Binding and Problem."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.feature import Feature, Line, Location
from skein.model.serialize import to_json

__all__ = [
    "Binding",
    "BoundLine",
    "Literal",
    "Plan",
    "Problem",
    "Reference",
    "Template",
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


@dataclass(frozen=True)
class Plan:
    """The checked, resolved form of a feature."""

    feature: Feature
    lines: tuple[BoundLine, ...]
    entry: str
    start: BoundLine | None
    required_inputs: tuple[str, ...]
    hash: str = ""


# Sub-line fields added after version 0.1.1. Left out of the hash while unset, so a plan
# that does not use them keeps its hash and a run started on 0.1.1 still resumes.
_LATER_SUBLINES = ("batch", "chunk")


def _without_unset(data: Any) -> Any:
    if isinstance(data, list):
        return [_without_unset(item) for item in data]
    if not isinstance(data, dict):
        return data
    sublines = "keep_going" in data and "doc_string" in data
    return {
        key: _without_unset(value)
        for key, value in data.items()
        if not (sublines and key in _LATER_SUBLINES and value is None)
    }


def plan_hash(plan: Plan) -> str:
    """SHA-256 of the canonical JSON of the plan, without the hash itself."""
    data = _without_unset(to_json(dataclasses.replace(plan, hash="")))
    data.pop("hash", None)
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def seal(plan: Plan) -> Plan:
    """Return the plan with its hash filled in."""
    return dataclasses.replace(plan, hash=plan_hash(plan))
