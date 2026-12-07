"""Decide what runs after a line: the only place that reads routes and handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from skein.engine.frames import (
    Action,
    Call,
    CallEach,
    End,
    Frame,
    Jump,
    Next,
    ReturnValue,
    RunState,
    Unwind,
)
from skein.model.plan import BoundLine
from skein.model.result import Failure, FrameRequest, Outcome
from skein.sdk.routes import matches

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


def next(
    line: BoundLine, outcome: Outcome, frame: Frame, state: RunState, rt: EngineRuntime
) -> Action:
    if outcome.is_ok:
        if isinstance(outcome.action, FrameRequest):
            return _request(outcome.action, line)
        if outcome.result is not None and line.step_id is not None:
            step = rt.definition(line)
            for route in line.line.sublines.routes:
                if matches(route.condition, outcome.result, step):
                    return Jump(route.target)
        return Next()
    failure = outcome.failure or Failure("error", "the line failed without a reason")
    if frame.called:
        return Unwind(failure)
    return End(True, failure)


def _request(request: FrameRequest, line: BoundLine) -> Action:
    if request.kind == "jump":
        return Jump(request.scenario)
    if request.kind == "call":
        return Call(request.scenario, line)
    if request.kind == "each":
        return CallEach(request.scenario, line, request.items, request.var)
    return ReturnValue(request.value)
