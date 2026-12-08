"""Feature, Scenario, Line, SubLines and Route."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from skein.model.binding import Reference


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
class CodeCondition:
    code: int | str


@dataclass(frozen=True)
class OutputCondition:
    output: str
    op: str
    value: str | int | float | bool


@dataclass(frozen=True)
class Route:
    condition: CodeCondition | OutputCondition
    target: str
    cap: int | None
    location: Location


@dataclass(frozen=True)
class GoTo:
    target: str


@dataclass(frozen=True)
class Run:
    target: str


@dataclass(frozen=True)
class Each:
    var: str
    source: Reference
    target: str


@dataclass(frozen=True)
class Return:
    value: Reference


@dataclass(frozen=True)
class Fail:
    reason: str


Control = GoTo | Run | Each | Return | Fail


@dataclass(frozen=True)
class SubLines:
    as_name: str | None = None
    retry: RetrySpec | None = None
    timeout: timedelta | None = None
    with_drivers: dict[str, str] = field(default_factory=dict)
    routes: tuple[Route, ...] = ()
    on_fail: str | None = None
    keep_going: bool = False
    doc_string: str | None = None
    batch: int | None = None  # In batches of <n>: rows per pass of an Each over Rows
    chunk: int | None = None  # In chunks of <size>: bytes per pass of an Each over a File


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


@dataclass(frozen=True)
class Background:
    watch_lines: tuple[Line, ...] = ()
    on_fail: str | None = None
    location: Location | None = None


@dataclass(frozen=True)
class Feature:
    name: str
    description: str
    tags: tuple[str, ...]
    background: Background
    scenarios: tuple[Scenario, ...]
    location: Location
