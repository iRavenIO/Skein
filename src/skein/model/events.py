"""Lifecycle event names and payloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

RUN_STARTED = "run.started"
SCENARIO_STARTED = "scenario.started"
STEP_BEFORE = "step.before"
STEP_RETRYING = "step.retrying"
STEP_FAILED = "step.failed"
STEP_AFTER = "step.after"
RUN_PAUSED = "run.paused"
RUN_RESUMED = "run.resumed"
RUN_FINISHED = "run.finished"

EVENTS = (
    RUN_STARTED,
    SCENARIO_STARTED,
    STEP_BEFORE,
    STEP_RETRYING,
    STEP_FAILED,
    STEP_AFTER,
    RUN_PAUSED,
    RUN_RESUMED,
    RUN_FINISHED,
)


@dataclass(frozen=True)
class Event:
    name: str
    data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.name not in EVENTS:
            raise ValueError(f"unknown event {self.name!r}; use one of {list(EVENTS)}")
