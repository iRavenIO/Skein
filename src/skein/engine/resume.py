"""Rebuild run state from the journal."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from skein.builtin.rows import WRITE_REJECTED_ID
from skein.engine import forks, frames
from skein.engine.branches import ROOT, Branch
from skein.engine.controls import ran_lines
from skein.engine.each import from_record
from skein.engine.frames import Decision, Frame, PendingCall, RunState
from skein.engine.otherwise import FINISHED as OTHERWISE_FINISHED
from skein.engine.otherwise import STARTED as OTHERWISE_STARTED
from skein.engine.otherwise import Saved, start_level
from skein.model.context import RunContext
from skein.model.events import RUN_RESUMED
from skein.model.feature import Run
from skein.model.plan import BoundLine, Plan, step_shapes
from skein.model.result import Failure, Outcome, Result, WaitState
from skein.model.serialize import from_json
from skein.storage import settled
from skein.storage.journal import branch_of
from skein.storage.services import RECORDS
from skein.storage.settled import LINE

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime


class ResumeError(ValueError):
    """The run cannot be resumed; the message says why and what to do."""


@dataclass
class Place:
    """Where a branch stands in its line."""

    line_execution: int = 0
    current: tuple[BoundLine, Frame] | None = None
    wait: WaitState | None = None
    # The execution number of the top frame's line that started and was not decided yet.
    started: int | None = None
    committed: bool = False
    # The caller's line after a called frame returned, until the caller moves on.
    returned: dict[str, Any] | None = None
    # The run stopped after this line (`--to`, `--pause`): it does not stop there again.
    stopped: bool = False
    # The line failed, and its OTHERWISE is at work.
    saved: Saved | None = None


@dataclass
class Rebuilt:
    state: RunState
    last: str = ""
    execution: int = 0
    finished: bool = False
    open: dict[str, dict[str, Any]] = field(default_factory=dict)
    results: dict[str, Result] = field(default_factory=dict)
    places: dict[str, Place] = field(default_factory=dict)  # by the id of the branch

    @property
    def pending(self) -> dict[str, Any] | None:
        """The last `attempt.started` of a line, gate or hook job with no finish yet."""
        return list(self.open.values())[-1] if self.open else None

    def place(self, branch: Branch) -> Place:
        return self.places.setdefault(branch.id, Place())


def _changed_step(plan: Plan, first: dict[str, Any], rt: EngineRuntime) -> str | None:
    """The sentence of a step whose values or outputs differ from those of the run.started
    record. A run of 0.10 or older has no such record."""
    now = step_shapes(plan, rt.steps)
    for step_id, then in first.get("steps", {}).items():
        if step_id in now and now[step_id] != then:
            return str(then["pattern"])
    return None


def rebuild(
    plan: Plan, records: list[dict[str, Any]], rt: EngineRuntime, force: bool = False
) -> Rebuilt:
    """Replay the journal into a run state. Replay runs no step; it only reads."""
    if not records or records[0]["type"] != "run.started":
        raise ResumeError("the journal does not start with run.started; the run cannot resume")
    first = records[0]
    if first.get("plan_hash") != plan.hash and not force:
        raise ResumeError(
            "the flow or its steps changed since the run started; "
            "resume with --force to continue anyway"
        )
    if not force and (changed := _changed_step(plan, first, rt)) is not None:
        raise ResumeError(
            f"the step {changed!r} no longer takes or gives what it did when the run started; "
            "resume with --force to continue anyway"
        )
    rt.last = dict(first.get("last", {}))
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
    rt.state, state.branch = state, state.main
    if state.stack:
        state.root = state.stack[0].ctx
    out.last = records[-1]["type"]
    rt.metrics = metrics
    rt.execution = out.execution
    for branch in state.branches.values():
        place = out.place(branch)
        branch.line.execution, branch.line.current = place.line_execution, place.current
    rt.use(state.main)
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
    if kind in RECORDS:
        # `Services.start` reads them; an execution number is used once.
        out.execution = max(out.execution, int(record["job_id"].rsplit("/", 3)[1]))
        return
    known = state.branches.get(branch_of(record))
    created = known is None and kind == "call"
    if created:  # its first record
        known = _new_branch(plan, record, out, rt)
    if kind == "branch.started":
        starter = state.branches[record["caller"]]
        line = _go_to(starter.stack[-1], record["line"], out.place(starter))
        starter.stack[-1].index += 1
        forks.make(state, starter, line, state.branch_name(starter, line), rt)
        return
    if kind == "run.paused" and "stop" in record:
        stopped = state.branches.get(record["stop"].get("branch", ROOT))
        if stopped is not None:
            out.place(stopped).stopped = True
        return
    if known is None:
        return  # a pass that ended has nothing left to restore
    state.branch = known
    place = out.place(known)
    top = state.stack[-1] if state.stack else None
    if kind == "line.started":
        assert top is not None
        top.index = next(
            i for i, bound in enumerate(top.lines) if bound.line.location.line == record["line"]
        )
        out.execution = max(out.execution, record["execution"])
        place.line_execution = record["execution"]
        place.current = top.lines[top.index], top
        place.wait = None
        place.started, place.committed, place.returned = record["execution"], False, None
        if isinstance(top.lines[top.index].line.control, Run):
            top.run_execution = record["execution"]
        place.stopped = False
        place.saved = Saved.of(record, None) if "failure" in record else None
    elif kind in (OTHERWISE_STARTED, OTHERWISE_FINISHED):
        assert top is not None
        place.saved = Saved.of(record, place.saved)
        place.stopped = False
        out.execution = max(out.execution, place.saved.execution, place.saved.number or 0)
        if kind == OTHERWISE_STARTED:
            place.committed = False  # of an outline: the rows of its file are there already
        if place.saved.level != LINE:
            top.pending = None  # the passes of the RUN line that failed have ended
        if kind == OTHERWISE_FINISHED:
            settled.add(state.settled, record, plan.feature.location.file)
            spent = record.get("metrics", {})
            top.count(spent)
            _add(metrics, spent)
    elif kind == "attempt.started":
        jobs[record["job_id"]] = record["job"]["step"]
        step = rt.steps.get(record["job"]["step"])
        # An async watcher is never waited for again, so it is not a pending job.
        if step is None or step.keyword != "Watch" or step.blocking:
            out.open[record["job_id"]] = record
        out.execution = max(out.execution, int(record["job_id"].rsplit("/", 3)[1]))
    elif kind == "attempt.finished" and record.get("cancelled"):
        if (started := out.open.get(record["job_id"])) is not None:
            out.open[record["job_id"]] = {**started, "cancelled": True}
    elif kind == "attempt.finished":
        out.open.pop(record["job_id"], None)
        out.results[record["job_id"]] = from_json(Result, record["result"])
        result = record["result"]
        step = rt.steps.get(jobs.get(record["job_id"], ""))
        file = (result.get("outputs") or {}).get("file")
        if step is not None and step.id == WRITE_REJECTED_ID and isinstance(file, dict):
            state.rejected.append(str(file.get("$file")))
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
        if place.started is not None or place.saved is not None:
            place.committed = True
        elif place.returned is not None:
            place.returned["commit"] = record
        if record.get("count", True):
            _add(metrics, record["metrics"])
        pending = top.pending
        if (
            pending is not None
            and pending.outline
            and pending.source is not None
            and max(len(pending.results), len(pending.ended)) == pending.source.count()
        ):
            top.pending = None
    elif kind == "jump":
        place.started, place.returned, place.saved = None, None, None
        if top is not None:
            top.pending = None  # a RUN line that failed after its passes
        if record.get("handler"):
            failure = from_json(Failure, record["failure"])
            state.failed, state.failure, state.in_handler = True, failure, True
            if state.stack:
                frames.settle(state.stack[0])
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
            frames.go_to(top, plan, record["scenario"])
            if record.get("failure") is not None:
                failure = from_json(Failure, record["failure"])
                top.ctx = dataclasses.replace(top.ctx, failure=failure.details())
        top = state.stack[-1]
        top.ctx = top.ctx.with_inputs(record["scenario"], record.get("given", {}))
        state.counters = dict(record.get("counters", {}))
        frames.follow(state, record["scenario"])
    elif kind == "call":
        place.started, place.returned, place.saved = None, None, None
        if not created:  # `_new_branch` made the first frame of a branch
            assert top is not None
            _call(plan, record, top, state, rt)
        frames.follow(state, record["scenario"])
    elif kind == "return":
        frame = state.stack.pop()
        frames.settle(frame)
        caller, pending, number = state.caller()
        parent = known.parent if not state.stack else None
        place = out.place(parent) if parent is not None else place
        place.started, place.saved = None, None
        place.stopped = False
        place.returned = {
            "line": pending.line,
            "record": record,
            "outline": pending.outline,
            "pass": number,
            "commit": None,
        }
        if pending.outline:
            state.failed_passes += bool(record["failed"])
            pending.settled += bool(record.get("settled"))
            frames._add_pass_metrics(pending, frame)
            if parent is not None:
                saved = record.get("failure")
                failed = from_json(Failure, saved) if saved is not None else None
                frames.pass_ended(state, record["value"], failed, record.get("rejected"), rt)
            elif not record["failed"]:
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
                caller.ctx = dataclasses.replace(frame.ctx, each=caller.ctx.each)
    elif kind == "join":
        assert top is not None
        _go_to(top, record["line"], place)
        forks.give(top, record["outputs"])
        scope = top.fork.frame if top.fork is not None else top
        for fork in scope.forks:
            fork.reported = fork.reported or fork.branch in record["reported"]
    elif kind == "branch.finished":
        if top is not None and top.fork is not None:
            top.fork.execution = top.run_execution
        saved = record.get("failure")
        frames.fork_ended(
            state,
            record["status"],
            record["outputs"],
            record["metrics"],
            from_json(Failure, saved) if saved is not None else None,
        )
    elif kind == "wait.checked":
        if record["execution"] == place.line_execution:
            place.wait = from_json(WaitState, record["state"])
    elif kind == "run.finished":
        out.finished = True
        state.failed = record.get("status") == "failed"
        state.returned = record.get("returned")
        if record.get("failure") is not None:
            state.failure = from_json(Failure, record["failure"])


def _go_to(frame: Frame, number: int, place: Place) -> BoundLine:
    """The frame is about to run this line: the one before it was decided."""
    place.started, place.returned, frame.pending = None, None, None
    place.stopped, place.saved = False, None
    frame.index = next(
        i for i, bound in enumerate(frame.lines) if bound.line.location.line == number
    )
    return frame.lines[frame.index]


def _new_branch(
    plan: Plan, record: dict[str, Any], out: Rebuilt, rt: EngineRuntime
) -> Branch | None:
    """The branch whose first record this is: a pass of the outline its caller waits for."""
    state = out.state
    parent = state.branches.get(record.get("caller", ""))
    if parent is None:
        return None
    caller = parent.stack[-1]
    if caller.pending is None:
        caller.pending = _outline_call(plan, record, caller, rt)
        caller.pending.name = state.branch_name(parent, caller.pending.line)
        out.place(parent).started = None
    pending = caller.pending
    pending.started = number = record["item"] + 1
    frame = frames.pass_frame(pending, caller, number, rt)
    branch = Branch(branch_of(record), [frame], parent=parent, number=number)
    state.branches[branch.id] = branch
    return branch


def _outline_call(
    plan: Plan, record: dict[str, Any], caller: Frame, rt: EngineRuntime
) -> PendingCall:
    """The `RUN` line of an outline, from the `call` record of its first pass."""
    line = caller.lines[caller.index]
    per = rt.outline(record["scenario"])
    assert per is not None, "a pass belongs to an outline"
    # From the first call record and the context, never from the current file: the Rows
    # an indexing job committed under the line's key, else the value of the source.
    committed = caller.ctx.outputs.get(line.key or "", {}).get("rows")
    value = committed if committed is not None else rt.resolve(line.params["source"], caller)
    return PendingCall(
        line,
        record["scenario"],
        plan.lines.index(line) + 1,
        outline=True,
        var=per.var,
        source=from_record(record, value),
        stop_on_failure=per.stop_on_failure,
        parallel=frames.parallel_passes(per) if "caller" in record else 0,
        given=record.get("given", {}),
    )


def _call(plan: Plan, record: dict[str, Any], caller: Frame, state: RunState, rt: Any) -> None:
    line = caller.lines[caller.index]
    position = plan.lines.index(line) + 1
    if "item" not in record:
        caller.pending = PendingCall(line, record["scenario"], position)
        recorded = record.get("activation")
        if recorded:
            state.activations += 1
        activation = recorded or frames.new_activation(state)
        ctx = caller.ctx.with_inputs(record["scenario"], record.get("given", {}))
        frame = frames.enter(plan, record["scenario"], ctx, caller.frame_id, activation)
        frame.called = True
        state.stack.append(frame)
        return
    if caller.pending is None:
        caller.pending = _outline_call(plan, record, caller, rt)
    frame = frames.pass_frame(caller.pending, caller, record["item"] + 1, rt)
    frame.path_start = len(state.branch.path)
    state.stack.append(frame)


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
        place = rebuilt.place(state.main)
        if place.started is None or not place.committed:
            raise ResumeError("the run stopped before its START line finished; start a new run")
        top.index, place.started = 1, None
    places = [(branch, rebuilt.place(branch)) for branch in state.branches.values()]
    # A `RUN` line whose call is not over has not run: a new stop on it still holds.
    calling = [
        frame.run_execution
        for branch, place in places
        for position, frame in enumerate(branch.stack)
        if frame.pending is not None
        or (place.returned is not None and position == len(branch.stack) - 1)
    ]
    rt.ran = ran_lines(records, *(place.started for _, place in places), *calling)
    rt.journal.append("run.resumed")
    rt.emit(RUN_RESUMED, at=top)
    for branch, place in places:
        rt.use(branch)
        # A run that stopped after a line decides that line first; it does not stop again.
        # After START, resume moves on without deciding it, so nothing is skipped.
        above = place.saved is not None and place.saved.level != LINE
        replays = place.started is not None or place.returned is not None or above
        rt.stop_skip = replays and place.stopped
        if above:
            _settle_again(branch, place, rebuilt, rt, rerun_interrupted)
        elif place.started is not None:
            _start_again(place, rebuilt, rt, rerun_interrupted)
        elif place.returned is not None:
            branch.decision = _returned(place.returned, state, rt)
    rt.use(state.main)
    return state


def _start_again(place: Place, rebuilt: Rebuilt, rt: EngineRuntime, rerun: bool) -> None:
    """Set up the line a branch was in, with the results its jobs already have."""
    assert place.started is not None
    # Of a line that failed, only the jobs of its OTHERWISE matter.
    execution = place.started if place.saved is None else place.saved.number
    _replay_jobs(place.started, execution, place, rebuilt, rt, rerun)
    rt.line.resumed_wait = place.wait if place.saved is None else None
    rt.line.saved = place.saved


def _settle_again(
    branch: Branch, place: Place, rebuilt: Rebuilt, rt: EngineRuntime, rerun: bool
) -> None:
    """Go on with the OTHERWISE of a RUN line or of a scenario."""
    saved, frame = place.saved, branch.stack[-1]
    assert saved is not None
    line = next(
        bound for bound in (*frame.lines, *rt.plan.lines) if bound.line.location.line == saved.line
    )
    _replay_jobs(saved.execution, saved.number, place, rebuilt, rt, rerun)
    start_level(branch, line, frame, saved, rt)


def _replay_jobs(
    started: int,
    execution: int | None,
    place: Place,
    rebuilt: Rebuilt,
    rt: EngineRuntime,
    rerun: bool,
) -> None:
    """Give the line that goes on the results of the jobs of an execution."""
    prefix = f"{rt.layout.run_id}/{execution}/"
    results = {k: v for k, v in rebuilt.results.items() if k.startswith(prefix)}
    pending = [record for job, record in rebuilt.open.items() if job.startswith(prefix)]
    rt.start_replay(started, results, pending[-1] if pending else None, place.committed, rerun)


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
        # The passes that are branches go on by themselves; `passes.fill` ends the line.
        return None if caller.pending.parallel else frames.next_pass(state, rt)
    if record["failed"]:
        saved = record.get("failure")
        failure = (
            from_json(Failure, saved)
            if saved is not None
            else Failure("error", "the called scenario failed")
        )
        if returned["outline"]:
            failure = frames.pass_failure(failure, returned["pass"], record.get("rejected"))
        return line, Outcome.failed(failure), caller
    value = record["value"]
    gave = bool(record.get("returned", value is not None))
    outputs = frames.returned_outputs(value, bool(record.get("named"))) if gave else {}
    return frames.finish_run(line, outputs, gave or bool(record.get("settled")), caller, rt)
