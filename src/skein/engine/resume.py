"""Rebuild run state from the journal."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from skein.engine import frames
from skein.engine.controls import ran_lines
from skein.engine.each import from_record
from skein.engine.frames import Decision, Frame, PendingCall, RunState
from skein.model.context import RunContext
from skein.model.events import RUN_RESUMED
from skein.model.plan import BoundLine, Plan
from skein.model.result import Failure, Outcome, Result, WaitState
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
    results: dict[str, Result] = field(default_factory=dict)
    # The execution number of the top frame's line that started and was not decided yet.
    started: int | None = None
    committed: bool = False
    # The caller's line after a called frame returned, until the caller moves on.
    returned: dict[str, Any] | None = None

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
        out.started, out.committed, out.returned = record["execution"], False, None
    elif kind == "attempt.started":
        jobs[record["job_id"]] = record["job"]["step"]
        step = rt.steps.get(record["job"]["step"])
        # An async watcher is never waited for again, so it is not a pending job.
        if step is None or step.keyword != "Watch" or step.blocking:
            out.open[record["job_id"]] = record
        out.execution = max(out.execution, int(record["job_id"].rsplit("/", 3)[1]))
    elif kind == "attempt.finished":
        out.open.pop(record["job_id"], None)
        out.results[record["job_id"]] = from_json(Result, record["result"])
        result = record["result"]
        step = rt.steps.get(jobs.get(record["job_id"], ""))
        failed = result["code"] == 1 or result.get("pending")
        if failed and step is not None and step.keyword != "Watch":
            _add(metrics, result.get("metrics", {}))
    elif kind == "hook.finished":
        out.open.pop(record["job_id"], None)
        out.results[record["job_id"]] = from_json(Result, record["result"])
    elif kind == "commit":
        assert top is not None
        ref = record["reference"]
        updated = top.ctx.commit(ref or "", record["outputs"], record["metrics"])
        if ref is None:
            updated = dataclasses.replace(
                updated, outputs={k: v for k, v in updated.outputs.items() if k != ""}
            )
        top.ctx = updated
        if out.started is not None:
            out.committed = True
        elif out.returned is not None:
            out.returned["commit"] = record
        if record.get("count", True):
            _add(metrics, record["metrics"])
        pending = top.pending
        if (
            pending is not None
            and pending.outline
            and pending.source is not None
            and len(pending.results) == pending.source.count()
        ):
            top.pending = None
    elif kind == "jump":
        out.started, out.returned = None, None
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
        out.started, out.returned = None, None
        _call(plan, record, top, state, rt)
        _entered(state, record["scenario"])
    elif kind == "return":
        frame = state.stack.pop()
        caller = state.stack[-1]
        pending = caller.pending
        assert pending is not None, "a returned frame always has a caller"
        out.started = None
        out.returned = {
            "line": pending.line,
            "record": record,
            "outline": pending.outline,
            "pass": len(pending.results) + 1,
            "commit": None,
        }
        if pending.outline:
            frames._add_pass_metrics(pending, frame)
            if not record["failed"]:
                pending.results.append(record["value"])
            elif not pending.stop_on_failure:
                if record.get("rejected") is not None:
                    pending.rejected.append(record["rejected"])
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
        recorded = record.get("activation")
        if recorded:
            state.activations += 1
        activation = recorded or frames.new_activation(state)
        frame = frames.enter(plan, record["scenario"], caller.ctx, caller.frame_id, activation)
        frame.called = True
        state.stack.append(frame)
        return
    if caller.pending is None:
        per = rt.outline(record["scenario"])
        assert per is not None, "a pass belongs to an outline"
        # From the first call record and the context, never from the current file: the Rows
        # an indexing job committed under the line's key, else the value of the source.
        committed = caller.ctx.outputs.get(line.key or "", {}).get("rows")
        value = committed if committed is not None else rt.resolve(line.params["source"], caller)
        caller.pending = PendingCall(
            line,
            record["scenario"],
            position,
            outline=True,
            var=per.var,
            source=from_record(record, value),
            stop_on_failure=per.stop_on_failure,
        )
    pending = caller.pending
    assert pending.source is not None
    item = pending.source.item(record["item"])
    ctx = caller.ctx.branch(record["frame"], {pending.var: item})
    frame = frames.enter(plan, record["scenario"], ctx, record["frame"])
    frame.called, frame.base_metrics = True, dict(ctx.metrics)
    frame.path_start = len(state.path)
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


def resume_run(
    plan: Plan,
    records: list[dict[str, Any]],
    rt: EngineRuntime,
    force: bool = False,
    rerun_interrupted: bool = False,
) -> RunState:
    """Rebuild a paused or interrupted run and set it up to go on (docs/03 §7)."""
    if records and records[-1]["type"] == "run.finished":
        raise ResumeError("the run already finished, so it is not paused or interrupted")
    rebuilt = rebuild(plan, records, rt, force)
    state = rebuilt.state
    if not state.stack:
        raise ResumeError("the journal has no frame left to run")
    top = state.stack[-1]
    if (
        plan.start is not None
        and top.frame_id == "root"
        and top.index == 0
        and len(state.path) == 1
        and not state.in_handler
    ):
        if rebuilt.started is None or not rebuilt.committed:
            raise ResumeError("the run stopped before its START line finished; start a new run")
        top.index, rebuilt.started = 1, None
    last = records[-1]
    # A run that stopped after a line decides that line first; it does not stop again.
    # After START, resume moves on without deciding it, so nothing is skipped.
    replays = rebuilt.started is not None or rebuilt.returned is not None
    rt.stop_skip = replays and last.get("type") == "run.paused" and last.get("stop") is not None
    rt.ran = ran_lines(records, rebuilt.started)
    rt.journal.append("run.resumed")
    rt.emit(RUN_RESUMED, at=top)
    if rebuilt.started is not None:
        prefix = f"{rt.layout.run_id}/{rebuilt.started}/"
        results = {k: v for k, v in rebuilt.results.items() if k.startswith(prefix)}
        pending = rebuilt.pending
        if pending is not None and not pending["job_id"].startswith(prefix):
            pending = None
        for result in results.values():
            # Running the line again counts these once more.
            if result.code == 1 or result.pending:
                _add(rt.metrics, {k: -v for k, v in result.metrics.items()})
        rt.start_replay(rebuilt.started, results, pending, rebuilt.committed, rerun_interrupted)
        rt.resume_state = rebuilt.wait
    elif rebuilt.returned is not None:
        state.decision = _returned(rebuilt.returned, state, rt)
    return state


def _returned(returned: dict[str, Any], state: RunState, rt: EngineRuntime) -> Decision | None:
    """Finish the caller's line of a frame that returned before the engine stopped."""
    line: BoundLine = returned["line"]
    record = returned["record"]
    caller = state.stack[-1]
    commit = returned["commit"]
    if commit is not None:
        result = Result(0, outputs=commit["outputs"], metrics=commit["metrics"])
        return line, Outcome.ok(result), caller
    if returned["outline"] and caller.pending is not None:
        return frames.next_pass(state, rt)
    if record["failed"]:
        saved = record.get("failure")
        failure = (
            from_json(Failure, saved)
            if saved is not None
            else Failure("error", "the called scenario failed")
        )
        if returned["outline"]:
            number = returned["pass"]
            item = (record.get("rejected") or {}).get("item", number - 1)
            failure = dataclasses.replace(
                failure, message=f"pass {number}, item index {item}: {failure.message}"
            )
        return line, Outcome.failed(failure), caller
    value = record["value"]
    if not record.get("returned", value is not None):
        return line, Outcome.ok(Result(0)), caller
    outputs = {"value": value}
    rt.commit_outputs(caller, line.key, outputs, {}, count=False)
    return line, Outcome.ok(Result(0, outputs=outputs)), caller
