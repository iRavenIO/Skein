"""The run loop over the frame stack."""

from __future__ import annotations

import dataclasses
import json
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from skein.engine import decide, frames
from skein.engine.controls import stops
from skein.engine.events import RootView
from skein.engine.frames import Frame, RunState
from skein.engine.runtime import EngineRuntime
from skein.model.controls import NO_CONTROLS
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import FrameView, Runtime
from skein.model.result import Failure, Outcome
from skein.model.serialize import to_json
from skein.storage.journal import JournalError
from skein.storage.snapshots import write_snapshot

RunStatus = Literal["passed", "failed", "skipped", "paused"]

EXIT_STATUS = {"passed": 0, "skipped": 0, "failed": 1, "invalid": 2, "paused": 3}


def run(plan: Plan, state: RunState, rt: EngineRuntime) -> RunStatus:
    rt.state = state
    fresh = state.is_new
    if state.is_new:
        state.is_new = False
        rt.journal.append("run.started", plan_hash=plan.hash, inputs=state.root.inputs)
        rt.record("run.started")
        # A run the engine never finishes must still say what it runs, so resume finds it.
        write_run_json(rt, state, "running", None)
        root = frames.enter(plan, plan.entry, state.root, "root")
        if plan.start is not None:
            outcome = guarded(rt.kind(plan.start).execute, plan.start, root, rt)
            state.root = root.ctx
            if outcome.is_failed:
                # The run never started, so no handler runs.
                failure = outcome.failure or Failure("error", "the START step failed")
                if failure.step is None:
                    failure = dataclasses.replace(
                        failure, step=plan.start.ref_name or plan.start.line.text
                    )
                state.failed, state.failure = True, failure
                return finish(state, "failed", rt)
            if outcome.result is not None and outcome.result.skipped:
                state.skip_reason = outcome.result.message or ""
                return finish(state, "skipped", rt)
            root.index = 1
        rt.emit("run.started", at=root)
        state.stack = [root]
        state.path = [plan.entry]
        rt.emit("scenario.started", scenario=plan.entry, frame="root", at=root)
        if plan.start is not None and stops((plan.start, outcome, root), state, rt):
            return stopped(state, rt)

    if not fresh:
        rt.record("run.resumed")
    decision: frames.Decision | None = state.decision
    state.decision = None
    while decision is not None:
        if stops(decision, state, rt):
            return stopped(state, rt)
        decision = frames.apply(decide.next(*decision, state, rt), state, rt)

    while state.stack:
        frame = state.stack[-1]
        line = frame.next_line()
        if line is None:
            decision = frames.end(state, rt)  # hands the frame's value to the caller
        else:
            outcome = guarded(rt.kind(line).execute, line, frame, rt)
            rt.end_replay()
            if outcome.is_paused:
                rt.wait_async_watchers()
                return finish(state, "paused", rt)
            decision = line, outcome, frame

        # Finishing a called frame finishes the caller's line, which is decided in turn.
        while decision is not None:
            if stops(decision, state, rt):
                return stopped(state, rt)
            action = decide.next(*decision, state, rt)
            decision = frames.apply(action, state, rt)

    status: RunStatus = "failed" if state.failed else "passed"
    rt.emit("run.finished", status=status, at=RootView(state.root))
    rt.wait_async_watchers()
    return finish(state, status, rt)


def guarded(
    execute: Callable[[BoundLine, FrameView, Runtime], Outcome],
    line: BoundLine,
    frame: Frame,
    rt: EngineRuntime,
) -> Outcome:
    try:
        return execute(line, frame, rt)
    except JournalError:
        raise
    except Exception as error:
        rt.log(f"line {line.line.location.line} raised:\n{traceback.format_exc()}")
        return Outcome.failed(Failure("error", f"{type(error).__name__}: {error}"))


def stopped(state: RunState, rt: EngineRuntime) -> RunStatus:
    """A stop matched (docs/21): pause after the committed line, before deciding it."""
    rt.wait_async_watchers()
    return finish(state, "paused", rt)


def finish(state: RunState, status: RunStatus, rt: EngineRuntime) -> RunStatus:
    if state.stack:
        state.root = state.stack[0].ctx
    exit_status = EXIT_STATUS[status]
    if status != "paused":
        # The last root snapshot is the final root context, as replay rebuilds it.
        write_snapshot(rt.layout, state.root)
    if status == "paused":
        write_run_json(rt, state, status, exit_status)
        # The last record of a paused run; resume looks for it. A crash before it leaves an
        # interrupted run, which resume continues from the journal.
        if rt.stopped is not None:
            rt.journal.append("run.paused", stop=rt.stopped)
        else:
            rt.journal.append("run.paused", waiting=waiting(rt))
        rt.record("run.paused", status=status, exit_status=exit_status)
        return status
    # The journal is the truth: its closing record comes first. A crash before run.json is
    # written leaves a finished journal, and `skein resume` completes run.json from it.
    rt.journal.append(
        "run.finished",
        status=status,
        exit_status=exit_status,
        failure=to_json(state.failure) if state.failure else None,
        metrics=dict(rt.metrics),
        path=list(state.root.path),
        reason=state.skip_reason,
    )
    rt.record("run.finished", status=status, exit_status=exit_status)
    write_run_json(rt, state, status, exit_status)
    return status


def waiting(rt: EngineRuntime) -> dict[str, Any] | None:
    """What a paused run waits for."""
    if rt.current is None or rt.wait_state is None:
        return None
    line = rt.current[0]
    wait = rt.wait_state
    return {
        "line": line.line.location.line,
        "step": line.ref_name,
        "text": f"{line.line.written_keyword} {line.line.text}",
        "deadline": wait.deadline.isoformat(),
        "next_check": wait.next_check.isoformat() if wait.next_check else None,
    }


def write_run_json(
    rt: EngineRuntime, state: RunState, status: str, exit_status: int | None
) -> None:
    data = {
        "id": rt.layout.run_id,
        "feature": rt.plan.feature.location.file,
        "status": status,
        "exit_status": exit_status,
        "path": list(state.root.path),
        "started": state.started,
        "finished": datetime.now(UTC).isoformat(),
        "metrics": dict(rt.metrics),
        "dry_run": rt.dry_run,
        "sample": rt.plan.sample,
        "failure": to_json(state.failure) if state.failure else None,
    }
    if rt.runlog is not None:
        data["log"] = rt.log_path
    if state.skip_reason is not None:
        data["reason"] = state.skip_reason
    data["controls"] = rt.stop.controls() if rt.stop is not None else dict(NO_CONTROLS)
    if rt.rerun_of is not None:
        data["rerun_of"] = rt.rerun_of
    if status == "paused":
        if rt.stopped is not None:
            data["stopped"] = rt.stopped
        else:
            data["waiting"] = waiting(rt)
    rt.store.write_bytes(
        rt.layout.run_json, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    )
