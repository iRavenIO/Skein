"""The scenario kind: Go to, Run, Each, Return, Fail with."""

from skein.kinds.base import BaseKind
from skein.model.definitions import StepDef
from skein.model.feature import Each, Fail, GoTo, Line, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, FrameRequest, Outcome, Result
from skein.sdk.values import source_kind, source_problem


class ScenarioKind(BaseKind):
    name = "scenario"
    keywords = ("Go to:", "Run", "Each", "Return", "Fail with")

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        if isinstance(line.control, (GoTo, Run, Each)) and line.control.target not in {
            s.name for s in plan.feature.scenarios
        }:
            problems.append(
                Problem(
                    "K004",
                    f"unknown scenario {line.control.target!r}",
                    line.location,
                    "Use the name of an existing scenario.",
                )
            )
        return problems

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        control = line.line.control
        rt.begin_line(line, frame)
        if isinstance(control, GoTo):
            return Outcome.ok(Result(0), FrameRequest("jump", control.target))
        if isinstance(control, Run):
            return Outcome.ok(Result(0), FrameRequest("call", control.target))
        if isinstance(control, Return):
            try:
                value = rt.resolve(control.value, frame)
            except ValueError as error:
                return Outcome.failed(Failure("error", str(error)))
            return Outcome.ok(Result(0), FrameRequest("return", value=value))
        if isinstance(control, Each):
            try:
                items = rt.resolve(control.source, frame)
            except ValueError as error:
                return Outcome.failed(Failure("error", str(error)))
            # Checked here too, for a source whose type the planner could not know (json).
            kind = source_kind(items)
            if kind is None:
                return Outcome.failed(
                    Failure(
                        "error",
                        f"Each needs a list, a Rows value or a File, not {type(items).__name__}",
                    )
                )
            sublines = line.line.sublines
            problem = source_problem(kind, sublines.batch, sublines.chunk)
            if problem is not None:
                return Outcome.failed(Failure("error", problem[1]))
            try:
                source = rt.each_source(line, frame, items)
            except ValueError as error:
                return Outcome.failed(Failure("error", str(error)))
            return Outcome.ok(
                Result(0), FrameRequest("each", control.target, source=source, var=control.var)
            )
        if isinstance(control, Fail):
            return Outcome.failed(Failure("fail_line", control.reason))
        return super().execute(line, frame, rt)
