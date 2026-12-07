"""Plan, BoundLine, Binding and Problem."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reference:
    """A `{...}` in a feature line: a value read from the run context."""

    namespace: str  # input | config | each | run | ref
    path: tuple[str, ...]
    optional: bool = False
