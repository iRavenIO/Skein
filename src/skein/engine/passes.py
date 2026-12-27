"""The passes of an outline with `IN PARALLEL {n}`: each is a branch of the run (docs/03 ·
Branches)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from skein.engine import frames
from skein.engine.branches import Branch
from skein.engine.frames import Decision, RunState
from skein.model.result import Outcome

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


def fill(branch: Branch, state: RunState, rt: EngineRuntime) -> Decision | None:
    """Start the next passes of the outline this branch waits for. When all have ended, the
    `RUN` line is finished: returns it, to be decided on."""
    caller = branch.stack[-1]
    pending = caller.pending
    assert pending is not None and pending.source is not None
    count = pending.source.count()
    while pending.halt is None and rt.stopped is None and pending.started < count:
        if pending.started - len(pending.ended) >= min(pending.parallel, rt.pool.limit):
            break
        start_pass(branch, state, rt)
    if pending.started > len(pending.ended):
        branch.wait_for("branches")
        return None
    if pending.halt is None and pending.started < count:
        branch.wait_for("stop")
        return None
    if pending.halt is not None:
        caller.pending = None
        return pending.line, Outcome.failed(pending.halt), caller
    frames.in_order(pending)
    return frames.finish_outline(state, rt)


def start_pass(branch: Branch, state: RunState, rt: EngineRuntime) -> None:
    """Start the next pass as a branch of its own. The caller's branch stays the one the
    engine works on."""
    caller = branch.stack[-1]
    pending = caller.pending
    assert pending is not None
    if not pending.name:
        pending.name = state.branch_name(branch, pending.line)
    pending.started += 1
    child = Branch(f"{pending.name}:{pending.started}", [], parent=branch, number=pending.started)
    state.branches[child.id] = child
    frame = frames.pass_frame(pending, caller, pending.started, rt)
    child.stack.append(frame)
    rt.use(child)
    frames.record_pass(pending, caller, frame, pending.started, rt, branch.id)
    frames.entered(state, rt, pending.scenario, frame.frame_id)
    rt.use(branch)
