"""The run loop over the frame stack."""

from __future__ import annotations

import dataclasses
import json
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from skein.engine import decide, frames
from skein.engine.events import RootView
from skein.engine.frames import Frame, RunState
from skein.engine.runtime import EngineRuntime
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import FrameView, Runtime
from skein.model.result import Failure, Outcome
from skein.model.serialize import to_json
from skein.storage.journal import JournalError

RunStatus = Literal["passed", "failed", "skipped", "paused"]

EXIT_STATUS = {"passed": 0, "skipped": 0, "failed": 1, "invalid": 2, "paused": 3}


def run(plan: Plan, state: RunState, rt: EngineRuntime) -> RunStatus:
    if state.is_new:
        state.is_new = False
        rt.journal.append("run.started", plan_hash=plan.hash)
        root = frames.enter(plan, plan.entry, state.root, "root")
        if plan.start is not None:
            outcome = guarded(rt.kind(plan.start).execute, plan.start, root, rt)
            state.root = root.ctx
            if outcome.is_failed:
                # The run never started, so no handler runs.
                failure = outcome.failure or Failure("error", "the When step failed")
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

    while state.stack:
        frame = state.stack[-1]
        line = frame.next_line()
        decision: frames.Decision | None
        if line is None:
            decision = frames.end(state, rt)  # hands the frame's value to the caller
        else:
            outcome = guarded(rt.kind(line).execute, line, frame, rt)
            if outcome.is_paused:
                return finish(state, "paused", rt)
            decision = line, outcome, frame

        # Finishing a called frame finishes the caller's line, which is decided in turn.
        while decision is not None:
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


def finish(state: RunState, status: RunStatus, rt: EngineRuntime) -> RunStatus:
    if state.stack:
        state.root = state.stack[0].ctx
    exit_status = EXIT_STATUS[status]
    write_run_json(rt, state, status, exit_status)
    rt.journal.append("run.finished", status=status, exit_status=exit_status)
    return status


def write_run_json(rt: EngineRuntime, state: RunState, status: str, exit_status: int) -> None:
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
        "failure": to_json(state.failure) if state.failure else None,
    }
    if state.skip_reason is not None:
        data["reason"] = state.skip_reason
    rt.store.write_bytes(
        rt.layout.run_json, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    )
