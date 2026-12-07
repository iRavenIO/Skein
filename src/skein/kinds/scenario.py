"""The scenario kind: Go to, Run, Each, Return, Fail with."""

from skein.kinds.base import BaseKind
from skein.model.definitions import StepDef
from skein.model.feature import Each, Fail, GoTo, Line, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, FrameRequest, Outcome, Result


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
            if not isinstance(items, list | tuple):
                return Outcome.failed(
                    Failure("error", f"Each needs a list, not {type(items).__name__}")
                )
            return Outcome.ok(
                Result(0),
                FrameRequest("each", control.target, items=tuple(items), var=control.var),
            )
        if isinstance(control, Fail):
            return Outcome.failed(Failure("fail_line", control.reason))
        return super().execute(line, frame, rt)
