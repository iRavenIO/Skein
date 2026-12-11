"""References and literals bound to step parameters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Reference:
    """A `{...}` in a feature line: a value read from the run context."""

    namespace: str  # input | config | each | run | ref
    path: tuple[str, ...]
    optional: bool = False


@dataclass(frozen=True)
class Literal:
    """A value written in the feature line itself."""

    value: Any


@dataclass(frozen=True)
class Template:
    """Text with references inside it, such as `MR {input.mr_iid} is ready`."""

    parts: tuple[str | Reference, ...]


Cell = Literal | Reference | Template


@dataclass(frozen=True)
class Table:
    """A data table under a step line: a header and rows of cells (docs/20 · Data tables)."""

    header: tuple[str, ...]
    rows: tuple[tuple[Cell, ...], ...]


Binding = Literal | Reference | Template | Table
