"""The run loop over the branches of a run (docs/03 · Branches)."""

from __future__ import annotations

import dataclasses
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from skein.engine import decide, forks, frames, otherwise, passes
from skein.engine.branches import Branch, Running
from skein.engine.controls import stops
from skein.engine.events import RootView
from skein.engine.frames import Frame, RunState
from skein.engine.inputs import message
from skein.engine.otherwise import raised
from skein.engine.runtime import EngineRuntime
from skein.kinds.base import work_of
from skein.model.controls import NO_CONTROLS
from skein.model.feature import Run
from skein.model.job import StepJob
from skein.model.plan import BoundLine, Plan, step_shapes
from skein.model.protocols import FrameView, Runtime
from skein.model.result import ERROR_LINES, Failure, Outcome, Result
from skein.model.serialize import to_json
from skein.model.work import AfterRuns, Request, RunJob, Sleep
from skein.storage.journal import JournalError
from skein.storage.settled import RUN_LINE, SCENARIO
from skein.storage.snapshots import write_snapshot

RunStatus = Literal["passed", "failed", "skipped", "paused"]

EXIT_STATUS = {"passed": 0, "skipped": 0, "failed": 1, "invalid": 2, "paused": 3}
PASSED_WITH_PROBLEMS = 5


def run(plan: Plan, state: RunState, rt: EngineRuntime) -> RunStatus:
    rt.state = state
    rt.use(state.main)
    rt.progress.open()
    fresh = state.is_new
    if state.is_new:
        state.is_new = False
        last = {"last": rt.last} if rt.last else {}
        shapes = step_shapes(plan, rt.steps)
        rt.journal.append(
            "run.started", plan_hash=plan.hash, steps=shapes, inputs=state.root.inputs, **last
        )
        rt.journal.sync()
        rt.record("run.started")
        # A run the engine never finishes must still say what it runs, so resume finds it.
        write_run_json(rt, state, "running", None)
        root = frames.enter(plan, plan.entry, state.root, "root")
        if plan.start is not None:  # it can skip the run, so the services come after it
            outcome = guarded(rt.kind(plan.start).execute, plan.start, root, rt)
            state.root = root.ctx
            rt.progress.end(plan.start, outcome, root)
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
    rt.services.start()
    ended = go_on(state, rt)
    rt.use(state.main)
    if not ended:
        rt.wait_async_watchers()
        return finish(state, same_inputs(state, "paused", rt), rt)
    status = same_inputs(state, "failed" if state.failed else "passed", rt)
    rt.emit("run.finished", status=status, at=RootView(state.root))
    rt.wait_async_watchers()
    return finish(state, status, rt)


def go_on(state: RunState, rt: EngineRuntime) -> bool:
    """Work on every branch until the run ends. False when it pauses or stops instead."""
    while state.main.live:
        for branch in list(state.branches.values()):
            if branch.status == "waiting" and branch.waits_for == "slot":
                assert branch.job is not None
                if rt.stopped is not None or not rt.has_slot(branch.job):
                    continue
                rt.use(branch)
                start_waiting(branch, branch.job, rt)
            if branch.status == "waiting" and branch.waits_for == "service" and rt.stopped is None:
                assert branch.job is not None
                rt.use(branch)
                start_waiting(branch, branch.job, rt)
            if branch.running is not None and branch.running.result is not None:
                answer, branch.running = branch.running.result, None
                branch.go_on(answer)
            if branch.status == "ready":
                rt.use(branch)
                advance(branch, state, rt)
        rt.renew()
        rt.journal.sync()
        if any(branch.status == "ready" for branch in state.branches.values()):
            continue
        if not wait(state, rt):
            return not state.main.live
    return True


def wait(state: RunState, rt: EngineRuntime) -> bool:
    """Wait until a branch can go on: its job finished, or its time came. False when none
    will before a resume."""
    sleeping = [
        branch
        for branch in state.branches.values()
        if branch.waits_for == "time" or (branch.waits_for == "check" and rt.stopped is None)
    ]
    first = min(sleeping, key=lambda branch: branch.wake, default=None)
    left = None if first is None else max(first.wake - time.monotonic(), 0)
    if rt.stopped is None and any(b.waits_for == "service" for b in state.branches.values()):
        turn = rt.services.poll_s if left is None else min(left, rt.services.poll_s)
        if rt.pool.running:
            rt.collect(turn)
        else:
            time.sleep(turn)
            rt.renew()
        if first is not None and time.monotonic() >= first.wake:
            first.go_on(True)
        return True
    if rt.pool.running:
        item = rt.collect(left)
        if item is not None:
            return True  # `go_on` finds the result
    elif left is not None:
        rt.sleep(left)
    if first is None:
        return False
    first.go_on(True)
    return True


def advance(branch: Branch, state: RunState, rt: EngineRuntime) -> None:
    """Go on with a branch until it waits or ends."""
    while branch.status == "ready":
        if branch.decision is not None:
            if otherwise.takes(branch, branch.decision):
                if rt.stopped is not None:
                    branch.wait_for("stop")
                    return
                failed, branch.decision = branch.decision, None
                otherwise.start_run_line(branch, failed, rt)
                continue
            rt.progress.end(*branch.decision)
            # Finishing a called frame finishes the caller's line, which is decided in turn.
            if rt.stopped is None and stops(branch.decision, state, rt):
                assert rt.stopped is not None
                if branch is not state.main:
                    rt.stopped["branch"] = branch.id
            if rt.stopped is not None:
                branch.wait_for("stop")
                return
            decision, branch.decision, branch.tried = branch.decision, None, False
            branch.held = decide.next(*decision, state, rt)
        if branch.held is not None:
            if forks.ends_frame(branch.held) and forks.running(branch.stack[-1]):
                branch.wait_for("branches")
                return
            if isinstance(branch.held, frames.Settle):
                if rt.stopped is not None:  # another branch stopped the run meanwhile
                    branch.wait_for("stop")
                    return
                taken, branch.held = branch.held, None
                otherwise.start_scenario(branch, taken, rt)
                continue
            action, branch.held = branch.held, None
            branch.decision = frames.apply(action, state, rt)
            continue
        if not branch.stack:
            branch.status = "done"
            return
        pending = branch.stack[-1].pending
        if pending is not None and pending.parallel:
            branch.decision = passes.fill(branch, state, rt)
            continue
        if branch.work is None:
            if rt.stopped is not None:
                branch.wait_for("stop")
                return
            frame = branch.stack[-1]
            line = frame.next_line()
            if line is None and not forks.end_scope(branch):
                continue
            if line is None:
                branch.decision = frames.end(state, rt)  # hands the frame's value to the caller
                continue
            if forks.is_fork(line, frame, rt):
                forks.start(branch, line, state, rt)
                continue
            branch.at = line, frame
            branch.line.begun = False
            branch.work = work_of(rt.kind(line), line, frame, rt)
            control = line.line.control
            if line.otherwise is not None and not isinstance(control, Run):
                branch.work = otherwise.work(branch.work, line, frame, rt)
            after = rt.scenarios[control.target].after if isinstance(control, Run) else ()
            if after:
                branch.work = forks.work_after(branch.work, after, line, frame, rt)
        outcome = step(branch, state, rt)
        if outcome is None:
            return
        assert branch.at is not None
        branch.work = None
        rt.end_replay()
        if outcome.is_paused:
            branch.wait_for("pause")
            return
        end_line(branch, outcome, *branch.at)


def end_line(branch: Branch, outcome: Outcome, line: BoundLine, frame: Frame) -> None:
    """The work of a branch has ended: that of a line, or the `OTHERWISE` of its `RUN` line or of
    its scenario."""
    level, branch.level = branch.level, ""
    if level == SCENARIO:
        assert branch.failure is not None
        branch.held = otherwise.end_scenario(outcome, frame, branch.failure)
        return
    if isinstance(line.line.control, Run) and not level:
        frame.run_execution = branch.line.execution
    branch.decision, branch.tried = (line, outcome, frame), level == RUN_LINE


def step(branch: Branch, state: RunState, rt: EngineRuntime) -> Outcome | None:
    """Go on with the line of a branch: its outcome, or None when it waits."""
    assert branch.work is not None and branch.at is not None
    try:
        while branch.status == "ready":
            request, branch.asked = branch.asked, None
            if request is None:
                answer, branch.answer = branch.answer, None
                error, branch.error = branch.error, None
                try:
                    if error is None:
                        request = branch.work.send(answer)
                    else:
                        request = branch.work.throw(error)
                except StopIteration as done:
                    outcome: Outcome = done.value
                    return outcome
            try:
                serve(request, branch, state, rt)
            except JournalError:
                raise
            except Exception as failed:
                if branch.at[0].otherwise is None and not branch.level:
                    raise
                branch.error = failed  # the line itself says what follows
        return None
    except JournalError:
        raise
    except Exception as error:
        return raised(error, branch.at[0], rt)


def serve(request: Request, branch: Branch, state: RunState, rt: EngineRuntime) -> None:
    """Answer the request of a line now, or make its branch wait for the answer."""
    alone = sum(other.live for other in state.branches.values()) == 1
    if isinstance(request, RunJob):
        found = rt.prepare_job(request.job)
        if isinstance(found, Result):
            branch.answer = found
        elif isinstance(found, Running):  # it runs since before a resume
            branch.running, branch.status = found, "running"
        else:
            branch.since = time.monotonic()
            begin(branch, found, rt)
    elif isinstance(request, AfterRuns):
        forks.join(branch, request, state, rt)
    elif rt.line.replaying:
        branch.answer = True
    elif isinstance(request, Sleep):
        if alone:
            rt.sleep(request.seconds)
        else:
            branch.wake = time.monotonic() + request.seconds
            branch.wait_for("time")
    elif alone or rt.wait_mode == "exit":
        branch.answer = rt.pause(request.until)
    else:
        branch.wake = time.monotonic() + rt.announce_wait(request.until)
        branch.wait_for("check")


def begin(branch: Branch, job: StepJob, rt: EngineRuntime) -> None:
    """Start a job, or make its branch wait for its services or for a free slot."""
    ready = rt.for_services(job, time.monotonic() - branch.since)
    if isinstance(ready, Result):
        branch.job = None
        branch.go_on(ready)
    elif ready is None:
        branch.job = job
        branch.wait_for("service")
    elif not rt.has_slot(ready):
        branch.job, branch.since = job, time.monotonic()
        branch.wait_for("slot")
    else:
        submit(branch, ready, rt)


def start_waiting(branch: Branch, job: StepJob, rt: EngineRuntime) -> None:
    """Start the job of a branch that waited for a service or for a free slot."""
    assert branch.at is not None
    try:
        begin(branch, job, rt)
    except JournalError:
        raise
    except Exception as error:
        if branch.at[0].otherwise is not None or branch.level:
            branch.error = error
        else:
            branch.work, branch.decision = (
                None,
                (branch.at[0], raised(error, branch.at[0], rt), branch.at[1]),
            )
        branch.go_on()


def submit(branch: Branch, job: StepJob, rt: EngineRuntime) -> None:
    branch.job = None
    branch.running = rt.submit_line_job(job)
    branch.status, branch.waits_for = "running", ""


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
        return raised(error, line, rt)


def stopped(state: RunState, rt: EngineRuntime) -> RunStatus:
    """A stop matched (docs/21): pause after the committed line, before deciding it."""
    rt.wait_async_watchers()
    return finish(state, same_inputs(state, "paused", rt), rt)


def same_inputs(state: RunState, status: RunStatus, rt: EngineRuntime) -> RunStatus:
    """The status of the run once its inputs are compared with the start (docs/09): a changed
    one fails it, or is a warning with `[skein] input_changed = "warn"`."""
    if rt.inputs is None:
        return status
    rt.inputs_changed = rt.inputs.changes(rt.journal)
    rt.warnings += rt.inputs.unread
    if not rt.inputs_changed:
        return status
    text = message(rt.inputs_changed, Path(rt.registry.root))
    if rt.registry.config.input_changed == "warn" or state.failure is not None:
        rt.warnings.append(text)
        return status
    state.failed, state.failure = True, Failure("input_changed", text)
    return "failed"


def exit_status_of(status: str, state: RunState, rt: EngineRuntime) -> int:
    """The exit status of a run: 5 for a passed run with failed passes, or with `--strict`
    one where a step went on after a driver error (docs/11)."""
    if status == "passed" and (state.failed_passes or (rt.strict and rt.metrics.get(ERROR_LINES))):
        return PASSED_WITH_PROBLEMS
    return EXIT_STATUS[status]


def finish(state: RunState, status: RunStatus, rt: EngineRuntime) -> RunStatus:
    rt.services.stop()  # before the last record, which ends the journal
    if state.stack:
        state.root = state.stack[0].ctx
    exit_status = exit_status_of(status, state, rt)
    if status != "paused":
        # The last root snapshot is the final root context, as replay rebuilds it.
        write_snapshot(rt.layout, state.root)
    rt.journal.sync()
    if status == "paused":
        write_run_json(rt, state, status, exit_status)
        # The last record of a paused run; resume looks for it. A crash before it leaves an
        # interrupted run, which resume continues from the journal.
        if rt.stopped is not None:
            rt.journal.append("run.paused", stop=rt.stopped)
        else:
            rt.journal.append("run.paused", waiting=waiting(rt))
        rt.journal.sync()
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
        **({"failed_passes": state.failed_passes} if state.failed_passes else {}),
        **({"returned": state.returned} if state.returned is not None else {}),
        **({"settled": state.settled} if state.settled else {}),
    )
    rt.journal.sync()
    rt.record("run.finished", status=status, exit_status=exit_status)
    write_run_json(rt, state, status, exit_status)
    return status


def waiting(rt: EngineRuntime) -> dict[str, Any] | None:
    """What a paused run waits for."""
    branches = rt.state.branches.values() if rt.state is not None else ()
    paused = next((b.line for b in branches if b.waits_for == "pause"), rt.line)
    if paused.current is None or paused.wait is None:
        return None
    line, wait = paused.current[0], paused.wait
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
        "trace_id": rt.trace_id,
        "failure": to_json(state.failure) if state.failure else None,
    }
    if rt.runlog is not None:
        data["log"] = rt.log_path
    if rt.inputs_changed:
        data["inputs_changed"] = [change.to_json() for change in rt.inputs_changed]
    if rt.inputs_resolved:
        data["inputs_resolved"] = rt.inputs_resolved
    if rt.strict:
        data["strict"] = True
    if rt.max_parallel is not None:
        data["max_parallel"] = rt.max_parallel
    data.update(rt.known)
    if state.failed_passes:
        data["failed_passes"] = state.failed_passes
    if state.returned is not None:
        data["returned"] = state.returned
    if state.settled:
        data["settled"] = state.settled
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
