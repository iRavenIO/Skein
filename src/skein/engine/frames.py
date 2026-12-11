"""The frame stack and its actions."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from skein.engine.each import ListSource
from skein.kinds.scenario import write_rejected
from skein.model.context import RunContext
from skein.model.feature import Per, scenarios_of
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import OutlineSource
from skein.model.result import Failure, Outcome, Result
from skein.model.serialize import to_json

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


@dataclass
class PendingCall:
    """A `RUN` line of a frame, waiting for the frame it pushed (a scenario or an outline)."""

    line: BoundLine
    scenario: str
    position: int
    outline: bool = False  # the scenario is an outline: one frame per item
    var: str = ""
    source: OutlineSource | None = None  # the outline's list, rows or bytes
    stop_on_failure: bool = False  # STOP ON FAILURE; without it a failed pass is recorded
    results: list[Any] = field(default_factory=list)
    failed: int = 0
    rejected: list[dict[str, Any]] = field(default_factory=list)  # one record per failed pass
    metrics: dict[str, float] = field(default_factory=dict)
    sized: int = 0  # how many results `size` counts: the JSON bytes of those results
    size: int = 0


@dataclass
class Frame:
    """One activation of a scenario: its lines, its position and its context."""

    scenario: str
    index: int
    ctx: RunContext
    frame_id: str
    lines: tuple[BoundLine, ...] = ()
    called: bool = False
    value: Any = None
    returned: bool = False  # a `Return` line ran, whatever its value
    pending: PendingCall | None = None
    base_metrics: dict[str, float] = field(default_factory=dict)
    # Unique per push of a frame, a plain `RUN` included; loop-cap counters use it.
    activation: str = ""
    path_start: int = 0  # where this frame's scenarios start in the run's path (for a pass)

    def __post_init__(self) -> None:
        self.activation = self.activation or self.frame_id

    def next_line(self) -> BoundLine | None:
        """The line at the current position. Applying an action moves the position."""
        return self.lines[self.index] if self.index < len(self.lines) else None


@dataclass
class RunState:
    stack: list[Frame]
    root: RunContext
    failed: bool = False
    counters: dict[str, int] = field(default_factory=dict)
    # How many plain `Run` frames were pushed; names the next activation.
    activations: int = 0
    is_new: bool = True
    failure: Failure | None = None
    started: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    path: list[str] = field(default_factory=list)
    in_handler: bool = False
    skip_reason: str | None = None
    # A line still to decide on before the next line runs, set by resume.
    decision: Decision | None = None


@dataclass(frozen=True)
class Next:
    """Continue with the line after the current one."""


@dataclass(frozen=True)
class Jump:
    """Continue the current frame at the first line of another scenario. A jump to a
    local handler carries the failure it handles."""

    scenario: str
    failure: Failure | None = None


@dataclass(frozen=True)
class Call:
    """Push a frame for a scenario on the caller's context."""

    scenario: str
    line: BoundLine


@dataclass(frozen=True)
class CallOutline:
    """Push one frame per item, one after another, each on a branch."""

    scenario: str
    line: BoundLine
    source: OutlineSource | tuple[Any, ...] | list[Any]  # a plain sequence is a list source
    var: str

    def __post_init__(self) -> None:
        if isinstance(self.source, tuple | list):
            object.__setattr__(self, "source", ListSource(self.source))


@dataclass(frozen=True)
class ReturnValue:
    """End the current frame with a value."""

    value: Any


@dataclass(frozen=True)
class Unwind:
    """End the current called frame; its failure becomes the caller's line failure."""

    failure: Failure


@dataclass(frozen=True)
class Handler:
    """Mark the run failed, drop every frame and run the global handler scenario."""

    scenario: str
    failure: Failure
    step: str | None = None


@dataclass(frozen=True)
class End:
    """Drop every frame and end the run."""

    failed: bool
    failure: Failure | None = None


Action = Next | Jump | Call | CallOutline | ReturnValue | Unwind | Handler | End

# A finished line still to be decided on: the line, its outcome and its frame.
Decision = tuple[BoundLine, Outcome, Frame]


def scenario_lines(plan: Plan) -> dict[str, tuple[BoundLine, ...]]:
    # The planner binds the root lines, then the scenarios' lines in written order, then the
    # Background lines.
    found: dict[str, tuple[BoundLine, ...]] = {}
    position = 0
    for scenario in scenarios_of(plan.feature):
        found[scenario.name] = plan.lines[position : position + len(scenario.lines)]
        position += len(scenario.lines)
    return found


def enter(plan: Plan, scenario: str, ctx: RunContext, frame_id: str, activation: str = "") -> Frame:
    return Frame(scenario, 0, ctx, frame_id, scenario_lines(plan)[scenario], activation=activation)


def new_activation(state: RunState) -> str:
    state.activations += 1
    return f"call-{state.activations}"


def apply(action: Action, state: RunState, rt: EngineRuntime) -> Decision | None:
    """The only function that changes `state.stack`. Returns a line still to decide on."""
    if isinstance(action, Next):
        state.stack[-1].index += 1
    elif isinstance(action, Jump):
        frame = state.stack[-1]
        frame.scenario = action.scenario
        frame.lines = scenario_lines(rt.plan)[action.scenario]
        frame.index = 0
        record: dict[str, Any] = {}
        if action.failure is not None:
            frame.ctx = dataclasses.replace(frame.ctx, failure=action.failure.details())
            record["failure"] = to_json(action.failure)
        rt.journal.append(
            "jump",
            frame=frame.frame_id,
            scenario=action.scenario,
            counters=dict(state.counters),
            **record,
        )
        _entered(state, rt, action.scenario, frame.frame_id)
    elif isinstance(action, Call):
        caller = state.stack[-1]
        caller.pending = PendingCall(action.line, action.scenario, _position(rt, action.line))
        frame = enter(rt.plan, action.scenario, caller.ctx, caller.frame_id, new_activation(state))
        frame.called = True
        state.stack.append(frame)
        rt.journal.append(
            "call", frame=frame.frame_id, scenario=action.scenario, activation=frame.activation
        )
        _entered(state, rt, action.scenario, frame.frame_id)
    elif isinstance(action, CallOutline):
        assert not isinstance(action.source, tuple | list), "wrapped in __post_init__"
        caller = state.stack[-1]
        caller.pending = PendingCall(
            action.line,
            action.scenario,
            _position(rt, action.line),
            outline=True,
            var=action.var,
            source=action.source,
            stop_on_failure=_per(rt, action.scenario).stop_on_failure,
        )
        return next_pass(state, rt)
    elif isinstance(action, ReturnValue):
        frame = state.stack[-1]
        frame.value = action.value
        frame.returned = True
        frame.index = len(frame.lines)
    elif isinstance(action, Unwind):
        frame = state.stack.pop()
        caller = state.stack[-1]
        pending = caller.pending
        assert pending is not None, "an unwound frame always has a caller"
        rejected = None
        if pending.outline:
            assert pending.source is not None
            number = len(pending.results) + 1
            item = pending.source.index_of(number - 1)
            failure = action.failure
            rejected = {
                "pass": number,
                "item": item,
                "reason": failure.reason,
                "message": failure.message,
                "step": failure.step,
            }
        rt.journal.append(
            "return",
            frame=frame.frame_id,
            value=None,
            failed=True,
            failure=to_json(action.failure),
            rejected=rejected,
        )
        if pending.outline:
            _add_pass_metrics(pending, frame)
            _pass_finished(state, rt, pending, frame, "failed")
            if not pending.stop_on_failure:
                assert rejected is not None
                pending.rejected.append(rejected)
                pending.results.append(None)
                pending.failed += 1
                return next_pass(state, rt)
        caller.pending = None
        failure = action.failure
        if pending.outline:
            number = len(pending.results) + 1
            failure = dataclasses.replace(
                failure,
                message=f"pass {number}, item index {rejected['item'] if rejected else 0}: "
                f"{failure.message}",
            )
        return pending.line, Outcome.failed(failure), caller
    elif isinstance(action, Handler):
        state.failed, state.failure, state.in_handler = True, action.failure, True
        ctx = state.stack[0].ctx if state.stack else state.root
        details = action.failure.details()
        if action.step is not None:
            details["step"] = action.step
        state.stack[:] = [
            enter(rt.plan, action.scenario, dataclasses.replace(ctx, failure=details), "root")
        ]
        rt.journal.append(
            "jump",
            frame="root",
            scenario=action.scenario,
            handler=True,
            failure=to_json(action.failure),
            step=action.step,
            counters=dict(state.counters),
        )
        _entered(state, rt, action.scenario, "root")
    else:
        if action.failed:
            state.failed = True
            state.failure = action.failure or state.failure
        if state.stack:
            state.root = state.stack[0].ctx
        state.stack.clear()
    return None


def end(state: RunState, rt: EngineRuntime) -> Decision | None:
    """The top frame has no next line: pop it and finish the caller's pending line."""
    frame = state.stack.pop()
    if not state.stack:
        state.root = frame.ctx
        return None
    returned = frame.returned or frame.value is not None
    rt.journal.append(
        "return", frame=frame.frame_id, value=frame.value, failed=False, returned=returned
    )
    caller = state.stack[-1]
    pending = caller.pending
    assert pending is not None, "a called frame always has a caller"
    if pending.outline:
        pending.results.append(frame.value)
        _add_pass_metrics(pending, frame)
        _pass_finished(state, rt, pending, frame, "passed", len(pending.results))
        return next_pass(state, rt)
    caller.pending = None
    caller.ctx = frame.ctx
    result = Result(0)
    if returned:
        result = Result(0, outputs={"value": frame.value})
        rt.commit_outputs(caller, pending.line.key, result.outputs, {}, count=False)
    return pending.line, Outcome.ok(result), caller


def next_pass(state: RunState, rt: EngineRuntime) -> Decision | None:
    caller = state.stack[-1]
    pending = caller.pending
    assert pending is not None and pending.source is not None
    over = _over_cap(pending, rt.registry.config.max_output_bytes)
    if over is not None:  # the line fails at once; this is not a failed pass
        caller.pending = None
        return pending.line, Outcome.failed(Failure("error", over)), caller
    number = len(pending.results) + 1
    if number <= pending.source.count():
        frame_id = f"{caller.frame_id}/{pending.position}.{number}"
        ctx = caller.ctx.branch(frame_id, {pending.var: pending.source.item(number - 1)})
        frame = enter(rt.plan, pending.scenario, ctx, frame_id)
        frame.called, frame.base_metrics = True, dict(ctx.metrics)
        frame.path_start = len(state.path)
        state.stack.append(frame)
        # The first call record of the line says how resume rebuilds its source.
        first = pending.source.to_record() if number == 1 else {}
        rt.journal.append(
            "call",
            frame=frame_id,
            scenario=pending.scenario,
            item=number - 1,
            at=pending.source.index_of(number - 1),
            parent=caller.frame_id,
            **first,
        )
        _entered(state, rt, pending.scenario, frame_id)
        return None
    caller.pending = None
    outputs: dict[str, Any] = {
        "results": list(pending.results),
        "failed": pending.failed,
        "rejected": None,
    }
    if pending.rejected:
        written = write_rejected(pending.line, caller, rt, pending.rejected)
        if isinstance(written, Failure):  # a failed WriteRejected job fails the RUN line
            return pending.line, Outcome.failed(written), caller
        outputs["rejected"] = written
    indexed = caller.ctx.outputs.get(pending.line.key or "", {}).get("rows")
    if indexed is not None:
        outputs["rows"] = indexed
    rt.commit_outputs(caller, pending.line.key, outputs, pending.metrics, count=False)
    return pending.line, Outcome.ok(Result(0, outputs=outputs, metrics=pending.metrics)), caller


def _pass_finished(
    state: RunState,
    rt: EngineRuntime,
    pending: PendingCall,
    frame: Frame,
    status: str,
    number: int | None = None,
) -> None:
    """The run log record of a pass that ended."""
    assert pending.source is not None
    number = number or len(pending.results) + 1
    where = pending.line.line.location.line
    fields: dict[str, Any] = {
        "line": where,
        "pass": number,
        "item": pending.source.index_of(number - 1),
        "status": status,
        "path": list(state.path[frame.path_start :]),
    }
    rt.record("pass.finished", context={"line": where}, **fields)


def _per(rt: EngineRuntime, scenario: str) -> Per:
    per = rt.outline(scenario)
    assert per is not None, "an outline always has its PER line"
    return per


def _over_cap(pending: PendingCall, limit: int) -> str | None:
    """The message when the JSON of `results` so far is larger than `limit` (docs/19, rule
    7). Each result is measured once; the list adds its brackets and separators."""
    for item in pending.results[pending.sized :]:
        pending.size += len(json.dumps(item, ensure_ascii=False).encode())
        pending.sized += 1
    total = pending.size + 2 + 2 * max(len(pending.results) - 1, 0)
    if total <= limit:
        return None
    return (
        f"the results of this outline are {total} bytes, over max_output_bytes ({limit}); "
        "return a File from each pass"
    )


def _add_pass_metrics(pending: PendingCall, frame: Frame) -> None:
    for name, value in frame.ctx.metrics.items():
        delta = value - frame.base_metrics.get(name, 0)
        if delta:
            pending.metrics[name] = pending.metrics.get(name, 0) + delta


def _position(rt: EngineRuntime, line: BoundLine) -> int:
    return rt.plan.lines.index(line) + 1


def _entered(state: RunState, rt: EngineRuntime, scenario: str, frame_id: str) -> None:
    state.path.append(scenario)
    # The root context's path mirrors the run's path; frames that share it see the change.
    for frame in state.stack:
        if frame.ctx.frame == "root":
            frame.ctx = dataclasses.replace(frame.ctx, path=list(state.path))
    state.root = dataclasses.replace(state.root, path=list(state.path))
    at = next((frame for frame in reversed(state.stack) if frame.frame_id == frame_id), None)
    rt.emit("scenario.started", scenario=scenario, frame=frame_id, at=at)
