"""The scenario kind: RUN, GO, RETURN and FAIL."""

import dataclasses
import difflib
from typing import Any

from skein.builtin.rows import INDEX_ROWS_ID, WRITE_REJECTED_ID
from skein.kinds.attempts import effective_retry, reason_of, run_with_retries, succeeded
from skein.kinds.base import BaseKind
from skein.model.binding import Literal
from skein.model.definitions import StepDef
from skein.model.feature import Fail, GoTo, Line, Per, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, FrameRequest, Outcome, Result
from skein.sdk.values import source_kind, source_problem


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

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        control = line.line.control
        rt.begin_line(line, frame)
        if isinstance(control, GoTo):
            return Outcome.ok(Result(0), FrameRequest("jump", control.target))
        if isinstance(control, Run):
            per = rt.outline(control.target)
            if per is None:
                return Outcome.ok(Result(0), FrameRequest("call", control.target))
            return run_outline(line, frame, rt, control.target, per)
        if isinstance(control, Return):
            try:
                value = rt.resolve(line.params.get("value", control.value), frame)
            except ValueError as error:
                return Outcome.failed(Failure("error", str(error)))
            return Outcome.ok(Result(0), FrameRequest("return", value=value))
        if isinstance(control, Fail):
            return Outcome.failed(Failure("fail_line", control.reason))
        return super().execute(line, frame, rt)


def run_outline(line: BoundLine, frame: FrameView, rt: Runtime, target: str, per: Per) -> Outcome:
    """`RUN` of an outline: resolve the source in this frame, index a list file, and ask for
    one pass per item."""
    binding = line.params.get("source")
    if binding is None:
        return Outcome.failed(Failure("error", f"the outline {target!r} has no source"))
    try:
        value = rt.resolve(binding, frame)
    except ValueError as error:
        return Outcome.failed(Failure("error", str(error)))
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
        indexed = index_rows(line, frame, rt, value)
        if isinstance(indexed, Failure):
            return Outcome.failed(indexed)
        value = indexed
        rt.commit_outputs(frame, line.key, {"rows": indexed}, {}, count=False)
    try:
        source = rt.outline_source(line, frame, value, per)
    except ValueError as error:
        return Outcome.failed(Failure("error", str(error)))
    return Outcome.ok(Result(0), FrameRequest("each", target, source=source, var=per.var))


def builtin_job(line: BoundLine, frame: FrameView, rt: Runtime, step_id: str, **params: Any) -> Any:
    """Run a built-in step for a `RUN` line, with the retries of a safe step. Returns the
    result, or the failure of the last attempt."""
    copy = dataclasses.replace(
        line,
        step_id=step_id,
        params={name: Literal(value) for name, value in params.items()},
        safe=True,
        drivers={},
    )
    step = rt.definition(copy)
    result, job = run_with_retries(
        copy, rt.build_job(copy, frame, fresh=True), effective_retry(copy, step), rt
    )
    if succeeded(result, step):
        return result
    return Failure(reason_of(result), result.message or "", result.code, job.attempt)


def index_rows(
    line: BoundLine, frame: FrameView, rt: Runtime, data: Any
) -> dict[str, Any] | Failure:
    """The `Rows` of a list file, made by one job of `IndexRows`."""
    fields = line.params.get("fields")
    names = fields.value if isinstance(fields, Literal) else []
    found = builtin_job(line, frame, rt, INDEX_ROWS_ID, data=data, fields=names)
    if isinstance(found, Failure):
        return found
    rows: dict[str, Any] = found.outputs["rows"]
    return rows


def write_rejected(
    line: BoundLine, frame: FrameView, rt: Runtime, records: list[dict[str, Any]]
) -> dict[str, Any] | Failure:
    """The `File` of `rejected.jsonl`, written by one job of `WriteRejected`."""
    found = builtin_job(line, frame, rt, WRITE_REJECTED_ID, records=records)
    if isinstance(found, Failure):
        return found
    file: dict[str, Any] = found.outputs["file"]
    return file
