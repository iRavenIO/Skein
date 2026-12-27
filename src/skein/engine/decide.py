"""Decide what runs after a line: the only place that reads routes and handlers."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

from skein.builtin.pick import condition_of
from skein.engine.frames import (
    Action,
    Call,
    CallOutline,
    End,
    Frame,
    Handler,
    Jump,
    Next,
    ReturnValue,
    RunState,
    Settle,
    Unwind,
)
from skein.model.definitions import StepDef
from skein.model.feature import GoTo, Route
from skein.model.plan import BoundLine, route_given
from skein.model.result import Failure, FrameRequest, Outcome, Result
from skein.sdk.routes import matches

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


def next(
    line: BoundLine, outcome: Outcome, frame: Frame, state: RunState, rt: EngineRuntime
) -> Action:
    if outcome.is_ok:
        if isinstance(outcome.action, FrameRequest):
            return _request(outcome.action, line, frame, state, rt)
        if outcome.result is None or line.step_id is None:
            return Next()
        step = rt.definition(line)
        route = next_route(line, outcome, step)
        if route is None:
            return Next()
        try:
            given = _route_given(line, route, frame, rt)
        except ValueError as error:
            return _failed(line, Failure("error", str(error)), frame, state, rt)
        if route.cap is None:
            return Jump(route.target, given=given)
        key = route_key(frame, route)
        taken = state.counters.get(key, 0)
        if taken < route.cap:
            state.counters[key] = taken + 1
            return Jump(route.target, given=given)
        outcome = Outcome.failed(
            Failure(
                "loop_cap",
                f"the route to {route.target!r} was already taken {route.cap} times",
                outcome.result.code,
            )
        )
    return _failed(line, outcome.failure, frame, state, rt)


def route_key(frame: Frame, route: Route) -> str:
    """Loop-cap counters are kept per activation of a frame and per route."""
    return f"{frame.activation}@{route.location.line}:{route.location.column}"


def ends_run(line: BoundLine, outcome: Outcome, frame: Frame) -> bool:
    """A failure that no line of the flow takes: the run ends here, after its `ON` handler. In a
    called scenario the caller decides, so the run can go on."""
    routed = any(route.condition.kind == "failed" for route in line.line.sublines.routes)
    return outcome.is_failed and not routed and not frame.called


def cap_failure(
    line: BoundLine, result: Result, frame: Frame, state: RunState, rt: EngineRuntime
) -> Failure | None:
    """The `loop_cap` failure of a line whose matched route is used up, decided before
    anything of the line is committed."""
    step = rt.definition(line)
    route = next_route(line, Outcome.ok(result), step)
    if route is None or route.cap is None:
        return None
    if state.counters.get(route_key(frame, route), 0) < route.cap:
        return None
    return Failure(
        "loop_cap",
        f"the route to {route.target!r} was already taken {route.cap} times",
        result.code,
    )


def _failed(
    line: BoundLine, failure: Failure | None, frame: Frame, state: RunState, rt: EngineRuntime
) -> Action:
    """The failure half of the chart in docs/03 §4."""
    failure = failure or Failure("error", "the line failed without a reason")
    if failure.step is None:
        failure = dataclasses.replace(failure, step=line.ref_name or line.line.text)
    for route in line.line.sublines.routes:
        if route.condition.kind == "failed":
            handling = dataclasses.replace(
                frame, ctx=dataclasses.replace(frame.ctx, failure=failure.details())
            )
            try:
                given = _route_given(line, route, handling, rt)
            except ValueError as error:
                failure = Failure("error", str(error), step=failure.step)
                break
            return Jump(route.target, failure, given, line.line.location.line)
    if frame.called and frame.otherwise is not None and not frame.tried:
        return Settle(failure, line)
    if frame.called:
        return Unwind(failure)
    if state.in_handler:
        rt.log(f"the handler scenario failed: {failure.reason}: {failure.message}")
        return End(True)
    handler = rt.plan.feature.background.handler
    if handler is not None:
        return Handler(handler, failure)
    return End(True, failure)


def _route_given(line: BoundLine, route: Route, frame: Frame, rt: EngineRuntime) -> dict[str, Any]:
    """What the `GO` of a route gives to a scenario with `NEEDS`."""
    number = line.line.sublines.routes.index(route)
    values = route_given(line.given, number)
    return {name: rt.resolve(value, frame) for name, value in values.items()}


def next_route(line: BoundLine, outcome: Outcome, step: StepDef) -> Route | None:
    """The first route under the line whose condition the result meets. A line that was skipped
    has no outputs, so it takes none."""
    assert outcome.result is not None
    if outcome.result.skipped:
        return None
    for route in line.line.sublines.routes:
        if matches(condition_of(route, line), outcome.result, step):
            return route
    return None


def _request(
    request: FrameRequest, line: BoundLine, frame: Frame, state: RunState, rt: EngineRuntime
) -> Action:
    if request.kind == "jump":
        control = line.line.control
        cap = control.cap if isinstance(control, GoTo) else None
        if cap is None:
            return Jump(request.scenario, given=request.given)
        key = f"{frame.activation}@{line.line.location.line}:{line.line.location.column}"
        taken = state.counters.get(key, 0)
        if taken >= cap:
            failure = Failure(
                "loop_cap", f"GO to {request.scenario!r} was already taken {cap} times"
            )
            return _failed(line, failure, frame, state, rt)
        state.counters[key] = taken + 1
        return Jump(request.scenario, given=request.given)
    if request.kind == "call":
        return Call(request.scenario, line, request.given)
    if request.kind == "each":
        assert request.source is not None, "an each request carries its source"
        return CallOutline(request.scenario, line, request.source, request.var, request.given)
    return ReturnValue(request.value, request.named)
