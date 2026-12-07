"""The scenario kind: Go to, Run, Each, Return, Fail with."""

from skein.kinds.base import BaseKind
from skein.model.definitions import StepDef
from skein.model.feature import Each, GoTo, Line, Run
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import FrameRequest, Outcome, Result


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
        if isinstance(control, GoTo):
            rt.begin_line(line, frame)
            return Outcome.ok(Result(0), FrameRequest("jump", control.target))
        return super().execute(line, frame, rt)
