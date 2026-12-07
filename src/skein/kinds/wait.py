"""The wait kind: Wait lines."""

from skein.kinds.base import BaseKind, capabilities
from skein.model.definitions import StepDef
from skein.model.feature import Line
from skein.model.plan import Problem
from skein.model.protocols import PlanView


class WaitKind(BaseKind):
    name = "wait"
    keywords = ("Wait",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        for cap in capabilities(line, definition, plan):
            if not cap.safe:
                problems.append(
                    Problem(
                        "K005",
                        f"Wait capability {cap.name} is not safe to repeat",
                        line.location,
                        "Use read-only or idempotent capabilities.",
                    )
                )
        return problems
