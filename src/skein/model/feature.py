"""Feature, Scenario, Line, SubLines and Route."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import timedelta
from fractions import Fraction

from skein.model.binding import Reference, Table

FEATURE_SUFFIX = ".skein"  # the extension of a flow file (docs/11)
ROOT = "(root)"
RETURNED = "return."  # the parameter of a `RETURN` line for the value named x: `return.x`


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
class Given:
    """What a call gives to a scenario with `NEEDS`: the values after its `[scenario]` mark,
    each a reference or a text in double quotes, and the words after each value."""

    values: tuple[Reference | str, ...]
    words: tuple[str, ...]


@dataclass(frozen=True)
class Route:
    condition: Condition
    target: str
    cap: int | None
    location: Location
    given: Given | None = field(default=None, metadata={"omit_default": True})


@dataclass(frozen=True)
class GoTo:
    target: str
    cap: int | None = None
    given: Given | None = field(default=None, metadata={"omit_default": True})


@dataclass(frozen=True)
class Run:
    target: str
    given: Given | None = field(default=None, metadata={"omit_default": True})


@dataclass(frozen=True)
class Return:
    """One value without a name, or `named` values: `RETURN {a} AS [x] AND {b} AS [y]`."""

    value: Reference | None
    named: tuple[tuple[str, Reference], ...] = field(default=(), metadata={"omit_default": True})


@dataclass(frozen=True)
class Fail:
    reason: str


@dataclass(frozen=True)
class OnceMark:
    """The start or the end of a call of a scenario with `ONCE`. The engine adds these two lines
    to the frame of the call; no flow file has them."""

    starts: bool


Control = GoTo | Run | Return | Fail | OnceMark


@dataclass(frozen=True)
class With:
    """`WITH <free text> [binding]`, or a sentence with a binding for each driver."""

    text: str
    names: tuple[str, ...]
    location: Location | None = None


@dataclass(frozen=True)
class Once:
    """`ONCE <free text> {value}`, or without a value."""

    text: str
    reference: Reference | None = None
    location: Location | None = None


@dataclass(frozen=True)
class Requires:
    """The tags of `REQUIRES [tag] AND [tag]` (docs/16)."""

    tags: tuple[str, ...]
    location: Location | None = None


@dataclass(frozen=True)
class Needs:
    """The inputs of a scenario: `NEEDS {a} because {b}`."""

    sentence: str
    names: tuple[str, ...]
    location: Location | None = None


@dataclass(frozen=True)
class Serve:
    """`SERVE [name]` in BACKGROUND: a service that runs beside the run."""

    name: str
    location: Location | None = None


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
    allow: str | None = field(default=None, metadata={"omit_default": True})  # ALLOW {3 | 5%}
    # IN PARALLEL {n}: how many passes may run at the same time.
    parallel: int | None = field(default=None, metadata={"omit_default": True})

    def allowance(self, passes: int) -> int | None:
        """How many of `passes` passes may fail, or None without `ALLOW`."""
        if self.allow is None:
            return None
        if not self.allow.endswith("%"):
            return int(self.allow)
        return math.floor(passes * Fraction(self.allow[:-1]) / 100)


@dataclass(frozen=True)
class SubLines:
    as_name: str | None = None
    retry: RetrySpec | None = None
    timeout: timedelta | None = None
    # Driver -> binding: the planner fills it from `withs`, since only the step knows its drivers.
    with_drivers: dict[str, str] = field(default_factory=dict)
    routes: tuple[Route, ...] = ()  # a route whose condition is `failed` is the local handler
    doc_string: str | None = None
    table: Table | None = None
    withs: tuple[With, ...] = field(default=(), metadata={"omit_default": True})
    once: Once | None = field(default=None, metadata={"omit_default": True})
    requires: Requires | None = field(default=None, metadata={"omit_default": True})
    # What is done when the line has failed: a line of its own, with `WITH`, `RETRY` and `TIMEOUT`.
    otherwise: Line | None = field(default=None, metadata={"omit_default": True})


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
    # IN PARALLEL and AFTER [S] AND [T], at the end of the scenario.
    parallel: bool = field(default=False, metadata={"omit_default": True})
    after: tuple[str, ...] = field(default=(), metadata={"omit_default": True})
    after_at: Location | None = field(default=None, metadata={"omit_default": True})
    # The sub-lines under the title.
    needs: Needs | None = field(default=None, metadata={"omit_default": True})
    requires: Requires | None = field(default=None, metadata={"omit_default": True})
    once: Once | None = field(default=None, metadata={"omit_default": True})
    # At the end, before PER: what is done when a line of the scenario has failed.
    otherwise: Line | None = field(default=None, metadata={"omit_default": True})


@dataclass(frozen=True)
class Background:
    watch_lines: tuple[Line, ...] = ()
    handler: str | None = None  # the target of its `ON [failed]`
    location: Location | None = None
    serves: tuple[Serve, ...] = field(default=(), metadata={"omit_default": True})
    handler_given: Given | None = field(default=None, metadata={"omit_default": True})


@dataclass(frozen=True)
class Feature:
    name: str
    description: str
    tags: tuple[str, ...]
    background: Background
    scenarios: tuple[Scenario, ...]
    location: Location
    root: Scenario | None = None  # the root lines, as a scenario named ROOT
    requires: Requires | None = field(default=None, metadata={"omit_default": True})


def scenarios_of(feature: Feature) -> tuple[Scenario, ...]:
    """The root lines (as the scenario ROOT), then the scenarios, in written order. The
    planner binds the lines of the scenarios in this order, then those of the Background."""
    return ((feature.root,) if feature.root else ()) + feature.scenarios


def input_key(scenario: str, name: str) -> str:
    """The key of an input of a scenario (`NEEDS`) among the loop variables of a context. A
    scenario name in it keeps it apart from them and from the inputs of other scenarios."""
    return f"{scenario}.{name}"
