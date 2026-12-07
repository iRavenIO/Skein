"""Decide what runs after a line: the only place that reads routes and handlers."""

from __future__ import annotations

from skein.engine.frames import Action, EndRun, Frame, Next, RunState
from skein.model.plan import BoundLine
from skein.model.result import Failure, Outcome


def next(line: BoundLine, outcome: Outcome, frame: Frame, state: RunState) -> Action:
    if outcome.is_ok:
        return Next()
    return EndRun(outcome.failure or Failure("error", "the line failed without a reason"))
