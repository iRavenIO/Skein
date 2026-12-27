"""References and literals bound to step parameters."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Reference:
    """A `{...}` in a flow line: a value read from the run context."""

    namespace: str  # input | config | each | run | last | ref; the planner also writes others
    path: tuple[str, ...]
    optional: bool = False


@dataclass(frozen=True)
class Literal:
    """A value written in the flow line itself."""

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


def binding_text(binding: Binding) -> str:
    """A bound parameter as the flow line writes it."""
    if isinstance(binding, Literal):
        return f"the value {json.dumps(binding.value, ensure_ascii=False)}"
    if isinstance(binding, Reference):
        mark = "?" if binding.optional else ""
        # A reference to a line's outputs is written without its namespace.
        parts = (
            binding.path
            if binding.namespace in ("ref", "unresolved")
            else (binding.namespace, *binding.path)
        )
        return "{" + ".".join(parts) + mark + "}"
    if isinstance(binding, Table):
        return f"a table of {len(binding.rows)} rows with the columns {', '.join(binding.header)}"
    text = "".join(part if isinstance(part, str) else binding_text(part) for part in binding.parts)
    return f"the text {json.dumps(text, ensure_ascii=False)}"
