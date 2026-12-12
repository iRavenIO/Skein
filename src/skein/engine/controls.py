"""Stops in the run loop (docs/21 · Stops): pause a run after a line has run.

A line has run when its outcome is committed and the engine is about to decide what comes
next. The controller asks `stops` before every decision; when it answers yes, the run
pauses and the decision is left to resume, which already finishes deciding a committed
line.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from skein.model.plan import executes
from skein.model.result import FrameRequest

if TYPE_CHECKING:
    from skein.engine.frames import Decision, RunState
    from skein.engine.runtime import EngineRuntime


def stops(decision: Decision, state: RunState, rt: EngineRuntime) -> bool:
    """Whether the run pauses before this decision. Sets `rt.stopped` when it does."""
    line, outcome, frame = decision
    action = outcome.action
    if outcome.is_ok and isinstance(action, FrameRequest) and action.kind in ("call", "each"):
        return False  # a RUN line that starts its call has not run yet
    if not executes(rt.plan, line):
        return False
    number = line.line.location.line
    first_time = number not in rt.ran
    rt.ran.add(number)
    stop = rt.stop
    if stop is None:
        return False
    if rt.stop_skip:
        # The line the run stopped after, decided now by resume: it does not stop again.
        rt.stop_skip = False
        return False
    if stop.every:
        if _in_a_later_pass(state):
            return False
    elif number not in stop.lines or not first_time:
        return False
    stopped: dict[str, Any] = {"line": number, "key": line.key, "by": stop.by}
    result = outcome.result
    if stop.by == "pause" and outcome.is_ok and result is not None and _is_outline(rt, line):
        results = result.outputs.get("results")
        if isinstance(results, list):
            stopped.update(passes=len(results), failed=result.outputs.get("failed", 0))
    rt.stopped = stopped
    return True


def _in_a_later_pass(state: RunState) -> bool:
    """Inside a pass after the first of an outline: `--pause` does not stop there."""
    return any(
        frame.pending is not None and frame.pending.outline and frame.pending.results
        for frame in state.stack
    )


def _is_outline(rt: EngineRuntime, line: Any) -> bool:
    control = line.line.control
    target = getattr(control, "target", None)
    return target is not None and rt.outline(target) is not None


def ran_lines(records: list[dict[str, Any]], open_execution: int | None) -> set[int]:
    """The lines that ran before a resume: every started line but the one still open."""
    return {
        record["line"]
        for record in records
        if record.get("type") == "line.started" and record.get("execution") != open_execution
    }
