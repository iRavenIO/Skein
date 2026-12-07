"""Decide what runs after a line: the only place that reads routes and handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from skein.engine.frames import Action, End, Frame, Next, RunState, Unwind
from skein.model.plan import BoundLine
from skein.model.result import Failure, Outcome

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


def next(
    line: BoundLine, outcome: Outcome, frame: Frame, state: RunState, rt: EngineRuntime
) -> Action:
    if outcome.is_ok:
        return outcome.action if outcome.action is not None else Next()
    failure = outcome.failure or Failure("error", "the line failed without a reason")
    if frame.called:
        return Unwind(failure)
    return End(True, failure)
