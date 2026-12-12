"""Run controls (docs/21): a stop pauses a run after a line has run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class Stop:
    """Where a run pauses. `lines`: the line numbers of `--to` (the first time each has
    run); `every`: after every line that runs (`--pause`); `by`: what the `stop` record
    and `run.json` name as the cause."""

    lines: frozenset[int] = field(default_factory=frozenset)
    every: bool = False
    by: Literal["to", "pause"] = "to"

    @classmethod
    def to(cls, line: int) -> Stop:
        return cls(frozenset({line}), False, "to")

    @classmethod
    def pause(cls, to: int | None = None) -> Stop:
        return cls(frozenset({to}) if to is not None else frozenset(), True, "pause")

    def controls(self) -> dict[str, int | bool | None]:
        """`run.json` `controls`: the `--to` line (or null) and whether `--pause` is on."""
        return {"to": min(self.lines) if self.lines else None, "pause": self.every}


NO_CONTROLS: dict[str, int | bool | None] = {"to": None, "pause": False}
