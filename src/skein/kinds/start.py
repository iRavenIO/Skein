"""The start kind: When lines."""

from skein.kinds.base import BaseKind, capabilities
from skein.model.definitions import StepDef
from skein.model.feature import Line
from skein.model.plan import Problem
from skein.model.protocols import PlanView


class StartKind(BaseKind):
    name = "start"
    keywords = ("When",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        scenarios = plan.feature.scenarios
        if not scenarios or not scenarios[0].lines or line != scenarios[0].lines[0]:
            problems.append(
                Problem(
                    "K002",
                    "When must be the first line of the first scenario",
                    line.location,
                    "Move this When line to the feature entry.",
                )
            )
        for cap in capabilities(line, definition, plan):
            if not cap.read_only:
                problems.append(
                    Problem(
                        "K003",
                        f"When capability {cap.name} is not read-only",
                        line.location,
                        "Use only read-only capabilities in When.",
                    )
                )
        return problems
