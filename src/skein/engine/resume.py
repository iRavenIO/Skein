"""Rebuild run state from the journal."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from skein.engine import frames
from skein.engine.frames import Frame, PendingCall, RunState
from skein.model.context import RunContext
from skein.model.events import RUN_RESUMED
from skein.model.feature import Each
from skein.model.plan import BoundLine, Plan
from skein.model.result import Failure, WaitState
from skein.model.serialize import from_json

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


class ResumeError(ValueError):
    """The run cannot be resumed; the message says why and what to do."""


@dataclass
class Rebuilt:
    state: RunState
    last: str = ""
    execution: int = 0
    line_execution: int = 0
    current: tuple[BoundLine, Frame] | None = None
    wait: WaitState | None = None
    finished: bool = False
    open: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def pending(self) -> dict[str, Any] | None:
        """The last `attempt.started` of a line, gate or hook job with no finish yet."""
        return list(self.open.values())[-1] if self.open else None


def rebuild(
    plan: Plan, records: list[dict[str, Any]], rt: EngineRuntime, force: bool = False
) -> Rebuilt:
    """Replay the journal into a run state. Replay runs no step; it only reads."""
    if not records or records[0]["type"] != "run.started":
        raise ResumeError("the journal does not start with run.started; the run cannot resume")
    first = records[0]
    if first.get("plan_hash") != plan.hash and not force:
        raise ResumeError(
            "the feature or its steps changed since the run started; "
            "resume with --force to continue anyway"
        )
    root_ctx = RunContext(
        rt.layout.run_id,
        inputs=dict(first.get("inputs", {})),
        config=rt.registry.config.config,
        path=[plan.entry],
    )
    state = RunState([], root_ctx, is_new=False, started=first["ts"])
    state.stack = [frames.enter(plan, plan.entry, root_ctx, "root")]
    state.path = [plan.entry]
    out = Rebuilt(state)
    jobs: dict[str, str] = {}
    metrics: dict[str, float] = {}
    for record in records[1:]:
        _replay(plan, record, out, jobs, metrics, rt)
    if state.stack:
        state.root = state.stack[0].ctx
    out.last = records[-1]["type"]
    rt.metrics = metrics
    rt.execution, rt.line_execution = out.execution, out.line_execution
    rt.current = out.current
    return out


def _replay(
    plan: Plan,
    record: dict[str, Any],
    out: Rebuilt,
    jobs: dict[str, str],
    metrics: dict[str, float],
    rt: EngineRuntime,
) -> None:
    state = out.state
    kind = record["type"]
    top = state.stack[-1] if state.stack else None
    if kind == "line.started":
        assert top is not None
        top.index = next(
            i for i, bound in enumerate(top.lines) if bound.line.location.line == record["line"]
        )
        out.execution = max(out.execution, record["execution"])
        out.line_execution = record["execution"]
        out.current = top.lines[top.index], top
        out.wait = None
    elif kind == "attempt.started":
        jobs[record["job_id"]] = record["job"]["step"]
        step = rt.steps.get(record["job"]["step"])
        # An async watcher is never waited for again, so it is not a pending job.
        if step is None or step.keyword != "Watch" or step.blocking:
            out.open[record["job_id"]] = record
        out.execution = max(out.execution, int(record["job_id"].rsplit("/", 3)[1]))
    elif kind == "attempt.finished":
        out.open.pop(record["job_id"], None)
        result = record["result"]
        step = rt.steps.get(jobs.get(record["job_id"], ""))
        failed = result["code"] == 1 or result.get("pending")
        if failed and step is not None and step.keyword != "Watch":
            _add(metrics, result.get("metrics", {}))
    elif kind == "hook.finished":
        out.open.pop(record["job_id"], None)
    elif kind == "commit":
        assert top is not None
        ref = record["reference"]
        updated = top.ctx.commit(ref or "", record["outputs"], record["metrics"])
        if ref is None:
            updated = dataclasses.replace(
                updated, outputs={k: v for k, v in updated.outputs.items() if k != ""}
            )
        top.ctx = updated
        if record.get("count", True):
            _add(metrics, record["metrics"])
        pending = top.pending
        if pending is not None and pending.each and len(pending.results) == len(pending.items):
            top.pending = None
    elif kind == "jump":
        if record.get("handler"):
            failure = from_json(Failure, record["failure"])
            state.failed, state.failure, state.in_handler = True, failure, True
            ctx = state.stack[0].ctx if state.stack else state.root
            details = failure.details()
            if record.get("step") is not None:
                details["step"] = record["step"]
            state.stack[:] = [
                frames.enter(
                    plan, record["scenario"], dataclasses.replace(ctx, failure=details), "root"
                )
            ]
        else:
            assert top is not None
            top.scenario = record["scenario"]
            top.lines = frames.scenario_lines(plan)[record["scenario"]]
            top.index = 0
            if record.get("failure") is not None:
                failure = from_json(Failure, record["failure"])
                top.ctx = dataclasses.replace(top.ctx, failure=failure.details())
        state.counters = dict(record.get("counters", {}))
        _entered(state, record["scenario"])
    elif kind == "call":
        assert top is not None
        _call(plan, record, top, state, rt)
        _entered(state, record["scenario"])
    elif kind == "return":
        frame = state.stack.pop()
        caller = state.stack[-1]
        pending = caller.pending
        assert pending is not None, "a returned frame always has a caller"
        if pending.each:
            frames._add_pass_metrics(pending, frame)
            if not record["failed"]:
                pending.results.append(record["value"])
            elif pending.keep_going:
                pending.results.append(None)
                pending.failed += 1
            else:
                caller.pending = None
        else:
            caller.pending = None
            if not record["failed"]:
                caller.ctx = frame.ctx
    elif kind == "wait.checked":
        if record["execution"] == out.line_execution:
            out.wait = from_json(WaitState, record["state"])
    elif kind == "run.finished":
        out.finished = True
        state.failed = record.get("status") == "failed"
        if record.get("failure") is not None:
            state.failure = from_json(Failure, record["failure"])


def _call(plan: Plan, record: dict[str, Any], caller: Frame, state: RunState, rt: Any) -> None:
    line = caller.lines[caller.index]
    position = plan.lines.index(line) + 1
    if "item" not in record:
        caller.pending = PendingCall(line, record["scenario"], position)
        frame = frames.enter(plan, record["scenario"], caller.ctx, caller.frame_id)
        frame.called = True
        state.stack.append(frame)
        return
    if caller.pending is None:
        control = line.line.control
        assert isinstance(control, Each)
        items = rt.resolve(control.source, caller)
        caller.pending = PendingCall(
            line,
            record["scenario"],
            position,
            each=True,
            var=control.var,
            items=list(items),
            keep_going=line.line.sublines.keep_going,
        )
    pending = caller.pending
    ctx = caller.ctx.branch(record["frame"], {pending.var: pending.items[record["item"]]})
    frame = frames.enter(plan, record["scenario"], ctx, record["frame"])
    frame.called, frame.base_metrics = True, dict(ctx.metrics)
    state.stack.append(frame)


def _entered(state: RunState, scenario: str) -> None:
    state.path.append(scenario)
    for frame in state.stack:
        if frame.ctx.frame == "root":
            frame.ctx = dataclasses.replace(frame.ctx, path=list(state.path))
    state.root = dataclasses.replace(state.root, path=list(state.path))


def _add(totals: dict[str, float], more: dict[str, float]) -> None:
    for name, value in more.items():
        totals[name] = totals.get(name, 0) + value


def resume_paused(
    plan: Plan, records: list[dict[str, Any]], rt: EngineRuntime, force: bool = False
) -> RunState:
    """Rebuild a paused run and set up its wait line to go on with the next check."""
    if not records or records[-1]["type"] != "run.paused":
        raise ResumeError("the run is not paused; only paused runs can resume yet")
    rebuilt = rebuild(plan, records, rt, force)
    if rebuilt.wait is None or rebuilt.current is None:
        raise ResumeError("the journal has no wait state for the paused line")
    rt.journal.append("run.resumed")
    rt.resume_state = rebuilt.wait
    rt.emit(RUN_RESUMED, at=rebuilt.current[1])
    return rebuilt.state
