"""Plan, BoundLine, Binding and Problem."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from skein.model.binding import Binding, Literal, Reference, Table, Template
from skein.model.definitions import StepDef
from skein.model.feature import Feature, Line, Location, Run, SubLines
from skein.model.serialize import to_json

__all__ = [
    "Binding",
    "BoundLine",
    "Literal",
    "Plan",
    "PlannedService",
    "Problem",
    "Reference",
    "Table",
    "Template",
    "change_each",
    "every_line",
    "executes",
    "plan_hash",
    "seal",
    "service_line",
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
    """One line of a flow, matched and bound."""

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
    # Where each tag comes from: project, step, flow, scenario or line. For people, so it is
    # not part of the plan hash either.
    tag_origins: dict[str, tuple[str, ...]] = field(
        default_factory=dict, metadata={"omit_default": True}
    )
    # The names of the values a `RUN` line of an outline collects (`RETURN … AS [x]`).
    returns: tuple[str, ...] = field(default=(), metadata={"omit_default": True})
    # What the line gives to a scenario with `NEEDS`: input -> value for a call, and
    # `<number of the ON line>:<input>` for the `GO` of its routes.
    given: dict[str, Binding] = field(default_factory=dict, metadata={"omit_default": True})
    # The value of its ONCE line, resolved; None without one.
    once: Binding | None = field(default=None, metadata={"omit_default": True})
    # On the first line of a scenario with ONCE under its title: that value, resolved.
    scenario_once: Binding | None = field(default=None, metadata={"omit_default": True})
    # Its OTHERWISE, matched and bound like a line. It has no key: its outputs take the place of
    # those of this line.
    otherwise: BoundLine | None = field(default=None, metadata={"omit_default": True})
    # On the first line of a scenario with an OTHERWISE at its end: that line, matched and bound.
    # Its `returns` are the names its outputs have in what the call returns.
    scenario_otherwise: BoundLine | None = field(default=None, metadata={"omit_default": True})


# In `returns` of the OTHERWISE of a scenario: its one output is the value of `RETURN {value}`.
UNNAMED = ""


def every_line(lines: Iterable[BoundLine]) -> Iterator[BoundLine]:
    """Each line, and after it its `OTHERWISE` and that of the scenario it is the first line of:
    all that a run can execute."""
    for bound in lines:
        yield bound
        if bound.otherwise is not None:
            yield bound.otherwise
        if bound.scenario_otherwise is not None:
            yield bound.scenario_otherwise


def step_shapes(plan: Plan, steps: Mapping[str, StepDef]) -> dict[str, dict[str, Any]]:
    """What the stored values of a run depend on, for each step that the flow uses."""
    lines = [*plan.lines, *([plan.start] if plan.start is not None else [])]
    return {
        bound.step_id: {
            "pattern": step.pattern,
            "params": {param.name: param.type for param in step.params},
            "outputs": dict(step.outputs),
        }
        for bound in every_line(lines)
        if bound.step_id is not None and (step := steps.get(bound.step_id)) is not None
    }


def change_each(bound: BoundLine, change: Callable[[BoundLine], BoundLine]) -> BoundLine:
    """The line and each `OTHERWISE` that comes with it, each changed."""
    changed = change(bound)
    if changed.otherwise is not None:
        changed = dataclasses.replace(changed, otherwise=change(changed.otherwise))
    if changed.scenario_otherwise is not None:
        instead = change(changed.scenario_otherwise)
        changed = dataclasses.replace(changed, scenario_otherwise=instead)
    return changed


@dataclass(frozen=True)
class PlannedService:
    """A service of the flow and where its job runs (docs/17 · Services of a run)."""

    name: str
    use: str
    contract: str
    location: Location
    tags: tuple[str, ...] = ()
    executor: str | None = None
    settings: dict[str, Any] = field(default_factory=dict)  # of the instance and the tags
    not_enforced: tuple[str, ...] = ()
    ready_timeout_s: float = 120.0


def service_line(service: PlannedService) -> BoundLine:
    """The `SERVE` line as a line: what places and checks a line then does so for a service."""
    text = f"[{service.name}]"
    line = Line("SERVE", "SERVE", "service", text, None, SubLines(), (), service.location)
    return BoundLine(
        line,
        None,
        executor=service.executor,
        tags=service.tags,
        settings=service.settings,
        not_enforced=service.not_enforced,
    )


@dataclass(frozen=True)
class Plan:
    """The checked, resolved form of a flow."""

    feature: Feature
    lines: tuple[BoundLine, ...]
    entry: str
    start: BoundLine | None
    required_inputs: tuple[str, ...]
    hash: str = ""
    sample: int | None = None  # `skein run --sample`
    # What the global handler's `GO` line gives to a scenario with `NEEDS`.
    handler_given: dict[str, Binding] = field(default_factory=dict, metadata={"omit_default": True})
    services: tuple[PlannedService, ...] = field(default=(), metadata={"omit_default": True})


def route_input(number: int, name: str) -> str:
    """The key in `BoundLine.given` of a value in the `GO` of the line's ON line `number`."""
    return f"{number}:{name}"


def route_given(given: dict[str, Binding], number: int) -> dict[str, Binding]:
    """The values that belong to one ON line, by the name of the input."""
    start = route_input(number, "")
    return {key[len(start) :]: value for key, value in given.items() if key.startswith(start)}


def plan_hash(plan: Plan) -> str:
    """SHA-256 of the canonical JSON of the plan, without the hash itself."""
    data = to_json(dataclasses.replace(plan, hash=""))
    data.pop("hash", None)
    names = ("otherwise", "scenario_otherwise")
    inside = [line.get(name) for line in data["lines"] for name in names]
    for line in [*data["lines"], data["start"], *inside]:
        if isinstance(line, dict):
            line.pop("line_hash", None)
            line.pop("tag_origins", None)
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
