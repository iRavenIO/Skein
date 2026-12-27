"""Runs of parallel scenarios: `IN PARALLEL` and `AFTER` at the end of a scenario (docs/03 ·
Branches)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skein.engine.branches import Branch
from skein.engine.frames import Action, End, Fork, Frame, Handler, RunState, Settle, Unwind
from skein.model.feature import Run
from skein.model.plan import BoundLine
from skein.model.result import Failure, Outcome
from skein.model.work import AfterRuns, Work
from skein.storage.snapshots import write_snapshot

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


def is_fork(line: BoundLine, frame: Frame, rt: EngineRuntime) -> bool:
    """Whether this line starts a parallel scenario beside its frame."""
    control = line.line.control
    return frame.fork is None and isinstance(control, Run) and rt.scenarios[control.target].parallel


def start(branch: Branch, line: BoundLine, state: RunState, rt: EngineRuntime) -> None:
    """Start the scenario of a `RUN` line on a new branch; this one goes on with the next
    line. A line that runs again, in a loop, first waits for its run before."""
    caller = branch.stack[-1]
    before = next((fork for fork in reversed(caller.forks) if fork.line is line), None)
    if before is not None and before.status == "running":
        branch.wait_for("branches")
        return
    if before is not None and fail_unreported(branch, [before]):
        return
    child = make(state, branch, line, state.branch_name(branch, line), rt)
    assert child.fork is not None
    rt.use(child)
    rt.journal.append(
        "branch.started",
        frame=caller.frame_id,
        line=line.line.location.line,
        scenario=child.fork.scenario,
        caller=branch.id,
    )
    rt.use(branch)
    caller.index += 1


def make(state: RunState, parent: Branch, line: BoundLine, name: str, rt: EngineRuntime) -> Branch:
    """The branch of a fork. Its first frame has a copy of the caller's context, without what
    the line gave in an earlier round, and only this line."""
    caller = parent.stack[-1]
    control = line.line.control
    assert isinstance(control, Run)
    fork = Fork(line, control.target, name, caller)
    frame_id = f"{caller.frame_id}/{rt.plan.lines.index(line) + 1}"
    ctx = caller.ctx.branch(frame_id, {})
    ctx.outputs.pop(line.key or "", None)
    frame = Frame(caller.scenario, 0, ctx, frame_id, (line,), called=True, activation=name)
    frame.fork, frame.base_metrics = fork, dict(ctx.metrics)
    child = Branch(name, [frame], parent=parent, fork=fork)
    caller.forks.append(fork)
    state.branches[name] = child
    return child


def fail_unreported(branch: Branch, forks: list[Fork]) -> bool:
    """Fail the `RUN` line of the first of these runs whose failure no line has seen."""
    for fork in forks:
        if fork.failure is not None and not fork.reported:
            fork.reported = True
            branch.stack[-1].run_execution = fork.execution
            branch.decision = fork.line, Outcome.failed(fork.failure), branch.stack[-1]
            return True
    return False


def running(frame: Frame) -> bool:
    return any(fork.status == "running" for fork in frame.forks)


def ends_frame(action: Action) -> bool:
    """Whether no line of the frame runs after this action. It first waits for what it started."""
    return isinstance(action, Settle | Unwind | Handler | End)


def end_scope(branch: Branch) -> bool:
    """The frame has no next line. False when it is not over yet: a parallel scenario it
    started still runs, or failed and fails the frame now."""
    frame = branch.stack[-1]
    if running(frame):
        branch.wait_for("branches")
        return False
    return not fail_unreported(branch, frame.forks)


def work_after(
    work: Work[Outcome], names: tuple[str, ...], line: BoundLine, frame: Frame, rt: EngineRuntime
) -> Work[Outcome]:
    """A `RUN` line whose scenario ends with `AFTER`: it starts when the runs it names ended,
    and fails when one of them failed."""
    failure = yield AfterRuns(names)
    if failure is not None:
        rt.begin_line(line, frame)
        return Outcome.failed(failure)
    return (yield from work)


def join(branch: Branch, request: AfterRuns, state: RunState, rt: EngineRuntime) -> None:
    """Answer `AFTER`: give the outputs of the named runs to the frame, or wait for them."""
    assert branch.at is not None
    line, frame = branch.at
    scope = frame.fork.frame if frame.fork is not None else frame
    named = [found for name in request.names for found in _latest(scope, name)]
    if any(fork.status == "running" for fork in named):
        branch.asked = request
        branch.wait_for("branches")
        return
    if rt.stopped is not None:
        branch.work = None
        branch.wait_for("stop")
        return
    failed = [fork for fork in named if fork.failure is not None]
    outputs = {fork.line.key or "": fork.outputs for fork in named if fork.outputs is not None}
    if rt.line.resumed is None:  # else the line started before the engine stopped
        rt.journal.append(
            "join",
            frame=frame.frame_id,
            line=line.line.location.line,
            outputs=outputs,
            reported=[fork.branch for fork in failed],
        )
        give(frame, outputs)
        rt.journal.sync()
        write_snapshot(rt.layout, frame.ctx)
    for fork in failed:
        fork.reported = True
    branch.answer = _after_failed(failed[0]) if failed else None


def give(frame: Frame, outputs: dict[str, Any]) -> None:
    for key, values in outputs.items():
        frame.ctx = frame.ctx.commit(key, values)


def _latest(scope: Frame, name: str) -> list[Fork]:
    """The last run of the line that `name` means; none when it did not run on this path."""
    for fork in reversed(scope.forks):
        if name in (fork.line.ref_name, fork.scenario):
            return [fork]
    return []


def _after_failed(fork: Fork) -> Failure:
    assert fork.failure is not None
    return Failure(
        "after_failed",
        f"the parallel scenario {fork.scenario!r} (line {fork.line.line.location.line}) failed: "
        f"{fork.failure.reason}: {fork.failure.message}",
    )
