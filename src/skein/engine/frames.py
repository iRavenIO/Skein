"""The frame stack and its actions."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import InitVar, dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from skein.engine.branches import ROOT, Branch
from skein.engine.each import ListSource
from skein.kinds.scenario import forget_call, write_rejected
from skein.model.context import RunContext
from skein.model.feature import Line, Location, OnceMark, Per, Run, SubLines, scenarios_of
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
    # With IN PARALLEL {n}, n above 1, each pass is a branch and passes end in any order.
    parallel: int = 0
    name: str = ""  # what the ids of the branches start with
    started: int = 0
    ended: dict[int, Any] = field(default_factory=dict)  # pass -> its value
    refused: dict[int, dict[str, Any]] = field(default_factory=dict)  # pass -> its `rejected`
    given: dict[str, Any] = field(default_factory=dict)  # the inputs of an outline with NEEDS
    halt: Failure | None = None  # no new pass starts; the line fails when the others ended
    settled: int = 0  # passes that failed, and that the OTHERWISE of the outline settled


@dataclass
class Fork:
    """A run of a parallel scenario: its `RUN` line runs on a branch of its own, and the frame
    that started it goes on."""

    line: BoundLine
    scenario: str
    branch: str
    frame: Frame  # the frame that started it
    status: str = "running"  # done or failed
    outputs: dict[str, Any] | None = None
    failure: Failure | None = None
    metrics: dict[str, float] = field(default_factory=dict)
    reported: bool = False  # its failure failed a line already
    execution: int = 0  # the execution number of its `RUN` line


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
    named: bool = False  # `value` holds one value per name
    pending: PendingCall | None = None
    base_metrics: dict[str, float] = field(default_factory=dict)
    # Unique per push of a frame, a plain `RUN` included; loop-cap counters use it.
    activation: str = ""
    forks: list[Fork] = field(default_factory=list)  # the parallel scenarios it started
    # The one frame that stands for the starting frame on the branch of a fork: it has only
    # the `RUN` line.
    fork: Fork | None = None
    # The last line of a call with ONCE, also when a GO goes on in another scenario.
    closing: tuple[BoundLine, ...] = ()
    path_start: int = 0  # where this frame's scenarios start in the run's path (for a pass)
    # The OTHERWISE at the end of the scenario that was called. It holds for the whole call, also
    # when a GO goes on in another scenario.
    otherwise: BoundLine | None = None
    tried: bool = False  # it has run, or runs now: once for a call
    settled: bool = False  # and it helped
    run_execution: int = 0  # the execution number of the last `RUN` line of this frame

    def __post_init__(self) -> None:
        self.activation = self.activation or self.frame_id

    def next_line(self) -> BoundLine | None:
        """The line at the current position. Applying an action moves the position."""
        return self.lines[self.index] if self.index < len(self.lines) else None

    def count(self, metrics: dict[str, float]) -> None:
        """Add metrics to its totals without a commit."""
        self.ctx = dataclasses.replace(self.ctx, metrics=_added(self.ctx.metrics, metrics))


@dataclass
class RunState:
    """A run: its branches, and what they share."""

    frames: InitVar[list[Frame]]  # the stack of the root branch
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
    failed_passes: int = 0  # of every outline of the run
    rejected: list[str] = field(default_factory=list)  # the paths of rejected.jsonl
    returned: dict[str, Any] | None = None  # what the entry scenario returned, by name
    # The failed lines that their OTHERWISE settled (`storage/settled.py`).
    settled: list[dict[str, Any]] = field(default_factory=list)
    branches: dict[str, Branch] = field(init=False)
    branch: Branch = field(init=False)  # the one the engine works on
    rounds: dict[str, int] = field(default_factory=dict)  # how often a line made branches

    def __post_init__(self, frames: list[Frame]) -> None:
        self.branch = Branch(ROOT, frames)
        self.branches = {ROOT: self.branch}

    @property
    def main(self) -> Branch:
        return self.branches[ROOT]

    def branch_name(self, branch: Branch, line: BoundLine) -> str:
        """What the ids of the branches of a line start with: the line, after the branch it
        runs in, and a number when the line made branches before (a loop, or a pass)."""
        name = f"{line.line.location.line}"
        if branch.id != ROOT:
            name = f"{branch.id}/{name}"
        self.rounds[name] = self.rounds.get(name, 0) + 1
        return name if self.rounds[name] == 1 else f"{name}#{self.rounds[name]}"

    def caller(self) -> tuple[Frame, PendingCall, int]:
        """The frame that called the one just ended, its `RUN` line, and the pass that ended."""
        branch = self.branch
        frame = self.stack[-1] if self.stack else None
        if frame is None:
            assert branch.parent is not None, "a called frame always has a caller"
            frame = branch.parent.stack[-1]
        assert frame.pending is not None, "a called frame always has a caller"
        number = len(frame.pending.results) + 1 if self.stack else branch.number
        return frame, frame.pending, number

    @property
    def stack(self) -> list[Frame]:
        """The frame stack of the branch the engine works on."""
        return self.branch.stack

    @stack.setter
    def stack(self, frames: list[Frame]) -> None:
        self.branch.stack = frames


@dataclass(frozen=True)
class Next:
    """Continue with the line after the current one."""


@dataclass(frozen=True)
class Jump:
    """Continue the current frame at the first line of another scenario. A jump to a
    local handler carries the failure it handles."""

    scenario: str
    failure: Failure | None = None
    given: dict[str, Any] = field(default_factory=dict)  # the inputs of a scenario with NEEDS
    line: int = 0  # the line whose failure it handles


@dataclass(frozen=True)
class Call:
    """Push a frame for a scenario on the caller's context."""

    scenario: str
    line: BoundLine
    given: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CallOutline:
    """Push one frame per item, one after another, each on a branch."""

    scenario: str
    line: BoundLine
    source: OutlineSource | tuple[Any, ...] | list[Any]  # a plain sequence is a list source
    var: str
    given: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.source, tuple | list):
            object.__setattr__(self, "source", ListSource(self.source))


@dataclass(frozen=True)
class ReturnValue:
    """End the current frame with a value."""

    value: Any
    named: bool = False
    settled: bool = False  # the OTHERWISE of the scenario gave it
    nothing: bool = False  # then: it has no outputs, so the call returns nothing


@dataclass(frozen=True)
class Settle:
    """A line of a call failed for good: run the `OTHERWISE` at the end of its scenario."""

    failure: Failure
    line: BoundLine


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


Action = Next | Jump | Call | CallOutline | ReturnValue | Settle | Unwind | Handler | End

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
    lines = scenario_lines(plan)[scenario]
    frame = Frame(scenario, 0, ctx, frame_id, lines, activation=activation)
    frame.otherwise = lines[0].scenario_otherwise if lines else None
    marks = once_marks(plan, scenario, lines)
    if marks:
        frame.closing = marks[1:]
        frame.lines = (marks[0], *lines, *frame.closing)
    return frame


def once_marks(plan: Plan, scenario: str, lines: tuple[BoundLine, ...]) -> tuple[BoundLine, ...]:
    """The two lines around a scenario with `ONCE` under its title: one asks for the record,
    one writes it. They stand at the line of `ONCE` and at the title."""
    found = next(s for s in scenarios_of(plan.feature) if s.name == scenario)
    if found.once is None or found.once.reference is None or not lines:
        return ()

    # Its jobs go where those of a RUN line of the scenario go.
    call = next(
        bound
        for bound in plan.lines
        if isinstance(bound.line.control, Run) and bound.line.control.target == scenario
    )

    def mark(text: str, starts: bool, at: Location) -> BoundLine:
        line = Line("ONCE", "ONCE", "scenario", text, OnceMark(starts), SubLines(), (), at)
        value = lines[0].scenario_once if starts else None
        return BoundLine(
            line, None, {}, None, executor=call.executor, settings=call.settings, once=value
        )

    return (
        mark(found.once.text, True, found.once.location or found.location),
        mark(f"{scenario} is done", False, found.location),
    )


def go_to(frame: Frame, plan: Plan, scenario: str) -> None:
    """Go on in the frame at the first line of a scenario."""
    frame.scenario, frame.index = scenario, 0
    frame.lines = (*scenario_lines(plan)[scenario], *frame.closing)


def new_activation(state: RunState) -> str:
    state.activations += 1
    return f"call-{state.activations}"


def apply(action: Action, state: RunState, rt: EngineRuntime) -> Decision | None:
    """The only function that changes `state.stack`. Returns a line still to decide on."""
    if isinstance(action, Next):
        state.stack[-1].index += 1
    elif isinstance(action, Jump):
        frame = state.stack[-1]
        go_to(frame, rt.plan, action.scenario)
        record: dict[str, Any] = {}
        if action.failure is not None:
            frame.ctx = dataclasses.replace(frame.ctx, failure=action.failure.details())
            record["failure"] = to_json(action.failure)
            rt.progress.handled(action.line, action.scenario)
        frame.ctx = frame.ctx.with_inputs(action.scenario, action.given)
        record |= given_record(action.given)
        rt.journal.append(
            "jump",
            frame=frame.frame_id,
            scenario=action.scenario,
            counters=dict(state.counters),
            **record,
        )
        entered(state, rt, action.scenario, frame.frame_id)
    elif isinstance(action, Call):
        caller = state.stack[-1]
        caller.pending = PendingCall(action.line, action.scenario, _position(rt, action.line))
        ctx = caller.ctx.with_inputs(action.scenario, action.given)
        frame = enter(rt.plan, action.scenario, ctx, caller.frame_id, new_activation(state))
        frame.called = True
        state.stack.append(frame)
        rt.journal.append(
            "call",
            frame=frame.frame_id,
            scenario=action.scenario,
            activation=frame.activation,
            **given_record(action.given),
        )
        entered(state, rt, action.scenario, frame.frame_id)
    elif isinstance(action, CallOutline):
        assert not isinstance(action.source, tuple | list), "wrapped in __post_init__"
        caller = state.stack[-1]
        per = _per(rt, action.scenario)
        caller.pending = PendingCall(
            action.line,
            action.scenario,
            _position(rt, action.line),
            outline=True,
            var=action.var,
            source=action.source,
            stop_on_failure=per.stop_on_failure,
            parallel=parallel_passes(per),
            given=action.given,
        )
        return None if caller.pending.parallel else next_pass(state, rt)
    elif isinstance(action, ReturnValue):
        frame = state.stack[-1]
        frame.value = action.value
        frame.returned = not action.nothing
        frame.named, frame.settled = action.named, action.settled
        frame.index = len(frame.lines)
    elif isinstance(action, Unwind):
        frame = state.stack[-1]
        if frame.closing:
            forget_call(frame.closing[0], frame, rt)
        state.stack.pop()
        settle(frame)
        if frame.fork is not None:
            end_fork(state, frame, action.failure, rt)
            return None
        caller, pending, number = state.caller()
        rejected = None
        if pending.outline:
            assert pending.source is not None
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
            state.failed_passes += 1
            _add_pass_metrics(pending, frame)
            _pass_finished(state, rt, pending, frame, "failed", number)
            if not state.stack:
                pass_ended(state, None, action.failure, rejected, rt)
                return None
            if not pending.stop_on_failure:
                assert rejected is not None
                pending.rejected.append(rejected)
                pending.results.append(None)
                pending.failed += 1
                return next_pass(state, rt)
        caller.pending = None
        failure = action.failure
        if pending.outline:
            failure = pass_failure(failure, number, rejected)
        return pending.line, Outcome.failed(failure), caller
    elif isinstance(action, Handler):
        state.failed, state.failure, state.in_handler = True, action.failure, True
        if state.stack:
            settle(state.stack[0])
        ctx = state.stack[0].ctx if state.stack else state.root
        details = action.failure.details()
        if action.step is not None:
            details["step"] = action.step
        frame = enter(rt.plan, action.scenario, dataclasses.replace(ctx, failure=details), "root")
        given = _handler_given(frame, rt)
        frame.ctx = frame.ctx.with_inputs(action.scenario, given)
        state.stack[:] = [frame]
        rt.journal.append(
            "jump",
            frame="root",
            scenario=action.scenario,
            handler=True,
            failure=to_json(action.failure),
            step=action.step,
            counters=dict(state.counters),
            **given_record(given),
        )
        entered(state, rt, action.scenario, "root")
    else:
        assert isinstance(action, End), "the controller starts the work of a Settle"
        if action.failed:
            state.failed = True
            state.failure = action.failure or state.failure
        if state.stack:
            settle(state.stack[0])
            state.root = state.stack[0].ctx
        state.stack.clear()
    return None


def given_record(given: dict[str, Any]) -> dict[str, Any]:
    """The part of a journal record with the inputs of a scenario, so that resume does not
    need the line that gave them."""
    return {"given": given} if given else {}


def _handler_given(frame: Frame, rt: EngineRuntime) -> dict[str, Any]:
    """What the global handler gives. A value that is missing is None: the handler runs."""
    given: dict[str, Any] = {}
    for name, value in rt.plan.handler_given.items():
        try:
            given[name] = rt.resolve(value, frame)
        except ValueError as error:
            rt.log(f"the handler has no value for {name}: {error}")
            given[name] = None
    return given


def returned_outputs(value: Any, named: bool) -> dict[str, Any]:
    """What a `RETURN` line gives to the caller: its named values, or one `value`."""
    return dict(value) if named else {"value": value}


def end(state: RunState, rt: EngineRuntime) -> Decision | None:
    """The top frame has no next line: pop it and finish the caller's pending line."""
    frame = state.stack.pop()
    settle(frame)
    if frame.fork is not None:
        end_fork(state, frame, None, rt)
        return None
    if not state.stack and state.branch.parent is None:
        state.root = frame.ctx
        if frame.returned:
            state.returned = returned_outputs(frame.value, frame.named)
        return None
    returned = frame.returned or frame.value is not None
    names = {"named": True} if frame.named else {}
    names |= {"settled": True} if frame.settled else {}
    rt.journal.append(
        "return", frame=frame.frame_id, value=frame.value, failed=False, returned=returned, **names
    )
    caller, pending, number = state.caller()
    if pending.outline:
        pending.settled += frame.settled
        _add_pass_metrics(pending, frame)
        _pass_finished(state, rt, pending, frame, "passed", number)
        if not state.stack:
            pass_ended(state, frame.value, None, None, rt)
            return None
        pending.results.append(frame.value)
        return next_pass(state, rt)
    caller.pending = None
    caller.ctx = dataclasses.replace(frame.ctx, each=caller.ctx.each)
    outputs = returned_outputs(frame.value, frame.named) if returned else {}
    return finish_run(pending.line, outputs, returned or frame.settled, caller, rt)


def finish_run(
    line: BoundLine, outputs: dict[str, Any], commits: bool, caller: Frame, rt: EngineRuntime
) -> Decision:
    """A `RUN` line whose call returned. A call that an `OTHERWISE` without outputs settled
    commits too, so that nothing of an earlier round of a loop is read as its own."""
    if commits:
        rt.commit_outputs(caller, line.key, outputs, {}, count=False)
    return line, Outcome.ok(Result(0, outputs=outputs)), caller


def settle(frame: Frame) -> None:
    """A frame ends: the metrics of the parallel scenarios it started are part of its own."""
    for fork in frame.forks:
        frame.count(fork.metrics)
    frame.forks = []


def _added(totals: dict[str, float], more: dict[str, float]) -> dict[str, float]:
    return {name: totals.get(name, 0) + more.get(name, 0) for name in {**totals, **more}}


def end_fork(state: RunState, frame: Frame, failure: Failure | None, rt: EngineRuntime) -> None:
    """The branch of a parallel scenario ended."""
    fork = frame.fork
    assert fork is not None
    outputs = frame.ctx.outputs.get(fork.line.key or "") if failure is None else None
    metrics = {
        name: value - frame.base_metrics.get(name, 0)
        for name, value in frame.ctx.metrics.items()
        if value != frame.base_metrics.get(name, 0)
    }
    status = "done" if failure is None else "failed"
    fork.execution = frame.run_execution
    rt.journal.append(
        "branch.finished",
        status=status,
        outputs=outputs,
        metrics=metrics,
        failure=to_json(failure) if failure is not None else None,
    )
    fork_ended(state, status, outputs, metrics, failure)


def fork_ended(
    state: RunState,
    status: str,
    outputs: dict[str, Any] | None,
    metrics: dict[str, float],
    failure: Failure | None,
) -> None:
    """Keep what a branch gave for those that wait for it, and drop it."""
    branch = state.branch
    fork = branch.fork
    assert fork is not None
    fork.status, fork.outputs, fork.metrics, fork.failure = status, outputs, metrics, failure
    branch.status = "done" if failure is None else "failed"
    del state.branches[branch.id]
    for other in state.branches.values():
        if other.waits_for == "branches":
            other.go_on()


def pass_failure(failure: Failure, number: int, rejected: dict[str, Any] | None) -> Failure:
    """The failure of the `RUN` line when STOP ON FAILURE ends the outline at this pass."""
    item = rejected["item"] if rejected else number - 1
    message = f"pass {number}, item index {item}: {failure.message}"
    return dataclasses.replace(failure, message=message)


def pass_ended(
    state: RunState,
    value: Any,
    failure: Failure | None,
    rejected: dict[str, Any] | None,
    rt: EngineRuntime,
) -> None:
    """A pass that is a branch ended: keep its value for the line that waits for it, and drop
    the branch."""
    branch = state.branch
    assert branch.parent is not None
    pending = branch.parent.stack[-1].pending
    assert pending is not None
    pending.ended[branch.number] = value
    branch.status = "done"
    if failure is not None:
        branch.status = "failed"
        if pending.stop_on_failure:
            pending.halt = pending.halt or pass_failure(failure, branch.number, rejected)
        else:
            pending.refused[branch.number] = rejected or {}
    _measure(pending, value)
    over = _over_cap(pending, rt.registry.config.max_output_bytes)
    if over is not None:
        pending.halt = pending.halt or Failure("error", over)
    del state.branches[branch.id]
    branch.parent.go_on()


def in_order(pending: PendingCall) -> None:
    """The values of passes that were branches, in the order of the items."""
    pending.results = [pending.ended[number] for number in sorted(pending.ended)]
    pending.rejected = [pending.refused[number] for number in sorted(pending.refused)]
    pending.failed = len(pending.refused)


def pass_frame(pending: PendingCall, caller: Frame, number: int, rt: EngineRuntime) -> Frame:
    """The frame of one pass, on a branch of the caller's context."""
    assert pending.source is not None
    frame_id = f"{caller.frame_id}/{pending.position}.{number}"
    ctx = caller.ctx.with_inputs(pending.scenario, pending.given)
    ctx = ctx.branch(frame_id, {pending.var: pending.source.item(number - 1)})
    frame = enter(rt.plan, pending.scenario, ctx, frame_id)
    frame.called, frame.base_metrics = True, dict(ctx.metrics)
    return frame


def record_pass(
    pending: PendingCall,
    caller: Frame,
    frame: Frame,
    number: int,
    rt: EngineRuntime,
    started_by: str = "",
) -> None:
    """Write the `call` record of a pass. One that is a branch names the branch that
    started it."""
    assert pending.source is not None
    # The first call record of the line says how resume rebuilds its source.
    first = pending.source.to_record() | given_record(pending.given) if number == 1 else {}
    rt.journal.append(
        "call",
        frame=frame.frame_id,
        scenario=pending.scenario,
        item=number - 1,
        at=pending.source.index_of(number - 1),
        parent=caller.frame_id,
        **({"caller": started_by} if started_by else {}),
        **first,
    )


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
        frame = pass_frame(pending, caller, number, rt)
        frame.path_start = len(state.branch.path)
        state.stack.append(frame)
        record_pass(pending, caller, frame, number, rt)
        entered(state, rt, pending.scenario, frame.frame_id)
        return None
    return finish_outline(state, rt)


def finish_outline(state: RunState, rt: EngineRuntime) -> Decision:
    """Every pass has ended: the outputs of the `RUN` line, or its failure."""
    caller = state.stack[-1]
    pending = caller.pending
    assert pending is not None
    caller.pending = None
    outputs: dict[str, Any] = {
        "results": list(pending.results),
        "failed": pending.failed,
        "rejected": None,
    }
    if any(line.scenario_otherwise for line in scenario_lines(rt.plan)[pending.scenario][:1]):
        outputs["settled"] = pending.settled
    for name in pending.line.returns:  # one list per name of `RETURN … AS [name]`
        outputs[name] = [
            item.get(name) if isinstance(item, dict) else None for item in pending.results
        ]
    if pending.rejected:
        written = write_rejected(pending.line, caller, rt, pending.rejected)
        if isinstance(written, Failure):  # a failed WriteRejected job fails the RUN line
            return pending.line, Outcome.failed(written), caller
        outputs["rejected"] = written
        state.rejected.append(str(written["$file"]))
    too_many = _too_many_failures(pending, _per(rt, pending.scenario), state)
    if too_many is not None:
        return pending.line, Outcome.failed(too_many), caller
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
    number: int,
) -> None:
    """The run log record of a pass that ended."""
    assert pending.source is not None
    where = pending.line.line.location.line
    fields: dict[str, Any] = {
        "line": where,
        "pass": number,
        "item": pending.source.index_of(number - 1),
        "status": status,
        "path": list(state.branch.path[frame.path_start :]),
    }
    rt.record("pass.finished", context={"line": where}, **fields)


def _per(rt: EngineRuntime, scenario: str) -> Per:
    per = rt.outline(scenario)
    assert per is not None, "an outline always has its PER line"
    return per


def parallel_passes(per: Per) -> int:
    """How many passes may run at the same time, or 0 when they run one after another."""
    return per.parallel if per.parallel is not None and per.parallel > 1 else 0


def _too_many_failures(pending: PendingCall, per: Per, state: RunState) -> Failure | None:
    """The failure of the `RUN` line when more passes failed than it allows: the `ALLOW` of
    its outline, or all but one without it (docs/20 · Failed passes)."""
    passes, allowed = len(pending.results), per.allowance(len(pending.results))
    if not pending.failed:
        return None
    where = f" (see {state.rejected[-1]})" if state.rejected else ""
    if allowed is None:
        if pending.failed < passes:
            return None
        return Failure("all_passes_failed", f"every pass failed, {passes} of {passes}{where}")
    if pending.failed <= allowed:
        return None
    return Failure(
        "too_many_failures",
        f"{pending.failed} of {passes} passes failed, and ALLOW {{{per.allow}}} FAILURES "
        f"allows {allowed}{where}",
    )


def _measure(pending: PendingCall, value: Any) -> None:
    pending.size += len(json.dumps(value, ensure_ascii=False).encode())
    pending.sized += 1


def _over_cap(pending: PendingCall, limit: int) -> str | None:
    """The message when the JSON of `results` so far is larger than `limit` (docs/19, rule
    7). Each result is measured once; the list adds its brackets and separators."""
    for item in pending.results[pending.sized :]:
        _measure(pending, item)
    total = pending.size + 2 + 2 * max(pending.sized - 1, 0)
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


def entered(state: RunState, rt: EngineRuntime, scenario: str, frame_id: str) -> None:
    follow(state, scenario)
    at = next((frame for frame in reversed(state.stack) if frame.frame_id == frame_id), None)
    rt.emit("scenario.started", scenario=scenario, frame=frame_id, at=at)


def follow(state: RunState, scenario: str) -> None:
    """Add a scenario to the path of the run, and to that of its branch."""
    state.path.append(scenario)
    state.branch.path.append(scenario)
    # The root context's path mirrors the run's path; frames that share it see the change.
    for frame in state.main.stack:
        if frame.ctx.frame == "root":
            frame.ctx = dataclasses.replace(frame.ctx, path=list(state.path))
    state.root = dataclasses.replace(state.root, path=list(state.path))
