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
from skein.model.definitions import StepDef
from skein.model.feature import Route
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
        if outcome.result is None or line.step_id is None:
            return Next()
        step = rt.definition(line)
        route = next_route(line, outcome, step)
        if route is None:
            return Next()
        if route.cap is None:
            return Jump(route.target)
        key = f"{frame.frame_id}@{route.location.line}:{route.location.column}"
        taken = state.counters.get(key, 0)
        if taken < route.cap:
            state.counters[key] = taken + 1
            return Jump(route.target)
        outcome = Outcome.failed(
            Failure(
                "loop_cap",
                f"the route to {route.target!r} was already taken {route.cap} times",
                outcome.result.code,
            )
        )
    failure = outcome.failure or Failure("error", "the line failed without a reason")
    if frame.called:
        return Unwind(failure)
    return End(True, failure)


def next_route(line: BoundLine, outcome: Outcome, step: StepDef) -> Route | None:
    """The first route under the line whose condition the result meets."""
    assert outcome.result is not None
    for route in line.line.sublines.routes:
        if matches(route.condition, outcome.result, step):
            return route
    return None


def _request(request: FrameRequest, line: BoundLine) -> Action:
    if request.kind == "jump":
        return Jump(request.scenario)
    if request.kind == "call":
        return Call(request.scenario, line)
    if request.kind == "each":
        return CallEach(request.scenario, line, request.items, request.var)
    return ReturnValue(request.value)
