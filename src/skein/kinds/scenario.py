"""The scenario kind: RUN, GO, RETURN and FAIL."""

import dataclasses
import difflib
from typing import Any

from skein.builtin.rows import INDEX_ROWS_ID, WRITE_REJECTED_ID
from skein.kinds.attempts import attempts, effective_retry, succeeded
from skein.kinds.base import BaseKind, drive
from skein.model.binding import Literal
from skein.model.definitions import StepDef
from skein.model.feature import RETURNED, Fail, GoTo, Line, OnceMark, Per, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, FrameRequest, Outcome, Result
from skein.model.work import Work
from skein.sdk.values import is_uri, source_kind, source_problem
from skein.storage.once import RECORD_ONCE_ID


class ScenarioKind(BaseKind):
    name = "scenario"
    keywords = ("RUN", "GO", "RETURN", "FAIL")

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        control = line.control
        names = [scenario.name for scenario in plan.feature.scenarios]
        if isinstance(control, GoTo | Run) and control.target not in names:
            close = difflib.get_close_matches(control.target, names, n=1)
            hint = (
                f"Did you mean {close[0]!r}?" if close else "Use the name of an existing scenario."
            )
            problems.append(
                Problem("K004", f"unknown scenario {control.target!r}", line.location, hint)
            )
        return problems

    def work(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
        control = line.line.control
        rt.begin_line(line, frame)
        if isinstance(control, GoTo | Run):
            try:
                given = {name: rt.resolve(value, frame) for name, value in line.given.items()}
            except ValueError as error:
                return Outcome.failed(Failure("error", str(error)))
            if isinstance(control, GoTo):
                return Outcome.ok(Result(0), FrameRequest("jump", control.target, given=given))
            per = rt.outline(control.target)
            if per is None:
                return Outcome.ok(Result(0), FrameRequest("call", control.target, given=given))
            return (yield from run_outline(line, frame, rt, control.target, per, given))
        if isinstance(control, Return):
            try:
                if control.value is not None:
                    value = rt.resolve(line.params.get("value", control.value), frame)
                else:
                    value = {
                        name: rt.resolve(line.params.get(RETURNED + name, reference), frame)
                        for name, reference in control.named
                    }
            except ValueError as error:
                return Outcome.failed(Failure("error", str(error)))
            named = bool(control.named)
            outputs = value if isinstance(value, dict) and named else {"value": value}
            yield from finish_call(line, frame, rt, outputs, named)
            return Outcome.ok(Result(0), FrameRequest("return", value=value, named=named))
        if isinstance(control, OnceMark):
            if control.starts:
                return (yield from start_call(line, frame, rt))
            yield from finish_call(line, frame, rt, {}, False)
            return Outcome.ok(Result(0))
        if isinstance(control, Fail):
            return Outcome.failed(Failure("fail_line", control.reason))
        return (yield from super().work(line, frame, rt))


def run_outline(
    line: BoundLine,
    frame: FrameView,
    rt: Runtime,
    target: str,
    per: Per,
    given: dict[str, Any],
) -> Work[Outcome]:
    """`RUN` of an outline: resolve the source in this frame, index a list file, and ask for
    one pass per item."""
    binding = line.params.get("source")
    if binding is None:
        return Outcome.failed(Failure("error", f"the outline {target!r} has no source"))
    try:
        value = rt.resolve(binding, frame)
    except ValueError as error:
        return Outcome.failed(Failure("error", str(error)))
    uri = value.get("$file") if isinstance(value, dict) else value
    if isinstance(uri, str) and is_uri(uri):
        return Outcome.failed(
            Failure(
                "error",
                f"PER does not read {uri} itself; index it with a step that uses the files "
                "driver, and write PER over the Rows of that step",
            )
        )
    # Checked here too, for a source whose type the planner could not know (json).
    kind = source_kind(value)
    if kind is None:
        return Outcome.failed(
            Failure(
                "error",
                f"PER needs a list, a Rows value or a file, not {type(value).__name__}",
            )
        )
    path = value if isinstance(value, str) else None
    problem = source_problem(kind, per.batch, per.chunk, path)
    if problem is not None:
        return Outcome.failed(Failure("error", problem[1]))
    if kind == "file" and per.chunk is None:  # a list file: one read, by a job
        before = rt.committed(frame, line.key)  # by this line, before the engine stopped
        indexed = before.get("rows") if before else None
        if indexed is None:
            indexed = yield from index_rows(line, frame, rt, value)
        if isinstance(indexed, Failure):
            return Outcome.failed(indexed)
        value = indexed
        rt.commit_outputs(frame, line.key, {"rows": indexed}, {}, count=False)
    try:
        source = rt.outline_source(line, frame, value, per)
    except ValueError as error:
        return Outcome.failed(Failure("error", str(error)))
    return Outcome.ok(
        Result(0), FrameRequest("each", target, source=source, var=per.var, given=given)
    )


def held(frame: FrameView) -> str:
    """The name under which a call with `ONCE` keeps what it knows of its record. No line can
    have it. It is in the journal, so a resume finds it."""
    return f"$once:{frame.activation}"


def start_call(line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
    """Before the first line of a call with `ONCE`: a call that was done before returns what it
    returned then."""
    if rt.dry_run:
        return Outcome.ok(Result(0))
    try:
        found = yield from builtin_job(
            line, frame, rt, RECORD_ONCE_ID, fresh=False, action="start", hold={}, outputs={}
        )
    except ValueError as error:
        return Outcome.failed(Failure("error", str(error)))
    if isinstance(found, Failure):
        return Outcome.failed(found)
    if not found.once:
        rt.commit_outputs(frame, held(frame), found.outputs, {}, count=False)
        return Outcome.ok(Result(0))
    outputs, named = found.outputs["outputs"], found.outputs["named"]
    if not outputs and rt.outline(frame.scenario) is None:
        named = True  # it returned nothing, so its RUN line has no outputs
    value = outputs if named else outputs.get("value")
    return Outcome.ok(found, FrameRequest("return", value=value, named=named))


def finish_call(
    line: BoundLine,
    frame: FrameView,
    rt: Runtime,
    outputs: dict[str, Any],
    named: bool,
    fresh: bool = False,
) -> Work[None]:
    """At the end of a call: write its record, when it has one. The work is done, so a record
    that cannot be written fails nothing; it stays `started`. `fresh` gives the job an execution
    number of its own, when the line has other jobs."""
    hold = frame.ctx.outputs.get(held(frame))
    if hold is None:
        return
    found = yield from builtin_job(
        line,
        frame,
        rt,
        RECORD_ONCE_ID,
        fresh=fresh,
        action="finish",
        hold={**hold, "named": named, "rerun": getattr(rt, "rerun_of", None) is not None},
        outputs=outputs,
    )
    if isinstance(found, Failure):
        rt.log(f"the record of ONCE could not be written: {found.message}")


def forget_call(line: BoundLine, frame: FrameView, rt: Runtime) -> None:
    """A call failed: remove its record, so that a later run does it again."""
    hold = frame.ctx.outputs.get(held(frame))
    if hold is None:
        return
    found = drive(
        builtin_job(line, frame, rt, RECORD_ONCE_ID, action="forget", hold=hold, outputs={}), rt
    )
    if isinstance(found, Failure):
        rt.log(f"the record of ONCE could not be removed: {found.message}")


def builtin_job(
    line: BoundLine,
    frame: FrameView,
    rt: Runtime,
    step_id: str,
    fresh: bool = True,
    **params: Any,
) -> Work[Any]:
    """Run a built-in step for a `RUN` line, with the retries of a safe step. Returns the
    result, or the failure of the last attempt."""
    copy = dataclasses.replace(
        line,
        step_id=step_id,
        params={name: Literal(value) for name, value in params.items()},
        safe=True,
        drivers={},
        once=line.once if isinstance(line.line.control, OnceMark) else None,
    )
    step = rt.definition(copy)
    result, job = yield from attempts(
        copy, rt.build_job(copy, frame, fresh=fresh), effective_retry(copy, step), rt
    )
    if succeeded(result, step):
        return result
    return Failure.of(result, job.attempt)


def index_rows(
    line: BoundLine, frame: FrameView, rt: Runtime, data: Any
) -> Work[dict[str, Any] | Failure]:
    """The `Rows` of a list file, made by one job of `IndexRows`."""
    fields = line.params.get("fields")
    names = fields.value if isinstance(fields, Literal) else []
    found = yield from builtin_job(line, frame, rt, INDEX_ROWS_ID, data=data, fields=names)
    if isinstance(found, Failure):
        return found
    rows: dict[str, Any] = found.outputs["rows"]
    return rows


def write_rejected(
    line: BoundLine, frame: FrameView, rt: Runtime, records: list[dict[str, Any]]
) -> dict[str, Any] | Failure:
    """The `File` of `rejected.jsonl`, written by one job of `WriteRejected`."""
    found = drive(builtin_job(line, frame, rt, WRITE_REJECTED_ID, records=records), rt)
    if isinstance(found, Failure):
        return found
    file: dict[str, Any] = found.outputs["file"]
    return file
