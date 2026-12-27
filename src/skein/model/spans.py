"""A span of a run: what a tracer gets (docs/17 · Tracing)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SPAN_KINDS = ("run", "branch", "line", "attempt", "call", "retry")  # each inside the one before
OK, ERROR = "ok", "error"


@dataclass(frozen=True)
class Span:
    """Something that began and ended in a run. The ids follow from the run, so the same work has
    the same span also after a resume."""

    trace_id: str  # 32 hexadecimal digits, `trace_id` of run.json
    span_id: str  # 16 hexadecimal digits
    parent_span_id: str | None  # None for the run
    kind: str  # one of SPAN_KINDS
    name: str
    start: str  # ISO 8601 with the offset of UTC
    end: str
    status: str  # ok or error
    attributes: dict[str, Any] = field(default_factory=dict)  # JSON, without a secret
