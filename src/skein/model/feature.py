"""Feature, Scenario, Line, SubLines and Route."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from skein.model.binding import Reference, Table

ROOT = "(root)"


@dataclass(frozen=True)
class Location:
    file: str
    line: int
    column: int = 1


@dataclass(frozen=True)
class RetrySpec:
    attempts: int
    every: timedelta


@dataclass(frozen=True)
class Condition:
    """The text of `ON [...]` (docs/20 · Conditions)."""

    kind: str  # failed | true | false | code | compare
    name: str = ""  # an output, a code name, or the code number as text
    op: str = ""  # "", "=", "!=", "<", "<=", ">", ">=" or "contains"
    value: str | int | float | bool | None = None


@dataclass(frozen=True)
class Route:
    condition: Condition
    target: str
    cap: int | None
    location: Location


@dataclass(frozen=True)
class GoTo:
    target: str
    cap: int | None = None


@dataclass(frozen=True)
class Run:
    target: str


@dataclass(frozen=True)
class Return:
    value: Reference


@dataclass(frozen=True)
class Fail:
    reason: str


Control = GoTo | Run | Return | Fail


@dataclass(frozen=True)
class Per:
    """The `PER [x] IN {source}` line of an outline and its sub-lines."""

    var: str
    source: Reference
    batch: int | None = None  # IN BATCHES OF <n>
    chunk: int | None = None  # IN CHUNKS OF <size>, in bytes
    sample: int | None = None  # SAMPLE <n>
    stop_on_failure: bool = False
    location: Location | None = None


@dataclass(frozen=True)
class SubLines:
    as_name: str | None = None
    retry: RetrySpec | None = None
    timeout: timedelta | None = None
    with_drivers: dict[str, str] = field(default_factory=dict)
    routes: tuple[Route, ...] = ()  # a route whose condition is `failed` is the local handler
    doc_string: str | None = None
    table: Table | None = None


@dataclass(frozen=True)
class Line:
    keyword: str
    written_keyword: str
    kind: str
    text: str
    control: Control | None
    sublines: SubLines
    tags: tuple[str, ...]
    location: Location


@dataclass(frozen=True)
class Scenario:
    name: str
    tags: tuple[str, ...]
    lines: tuple[Line, ...]
    location: Location
    outline: bool = False
    per: Per | None = None


@dataclass(frozen=True)
class Background:
    watch_lines: tuple[Line, ...] = ()
    handler: str | None = None  # the target of its `ON [failed]`
    location: Location | None = None


@dataclass(frozen=True)
class Feature:
    name: str
    description: str
    tags: tuple[str, ...]
    background: Background
    scenarios: tuple[Scenario, ...]
    location: Location
    root: Scenario | None = None  # the root lines, as a scenario named ROOT


def scenarios_of(feature: Feature) -> tuple[Scenario, ...]:
    """The root lines (as the scenario ROOT), then the scenarios, in written order. The
    planner binds the lines of the scenarios in this order, then those of the Background."""
    return ((feature.root,) if feature.root else ()) + feature.scenarios
