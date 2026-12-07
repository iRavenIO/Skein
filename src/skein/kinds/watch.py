"""The watch kind: Watch lines."""

from skein.kinds.base import BaseKind
from skein.model.definitions import StepDef
from skein.model.events import EVENTS
from skein.model.feature import Line
from skein.model.plan import Problem
from skein.model.protocols import PlanView


class WatchKind(BaseKind):
    name = "watch"
    keywords = ("Watch",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        if line not in plan.feature.background.watch_lines:
            problems.append(
                Problem(
                    "K006",
                    "Watch lines belong in Background",
                    line.location,
                    "Move this line into Background.",
                )
            )
        if definition is not None:
            if not definition.events or any(event not in EVENTS for event in definition.events):
                problems.append(
                    Problem(
                        "K007",
                        "Watch must declare known lifecycle events",
                        line.location,
                        f"Use events from: {', '.join(EVENTS)}.",
                    )
                )
            if definition.blocking and set(definition.events) != {"step.before"}:
                problems.append(
                    Problem(
                        "K008",
                        "a blocking Watch may only observe step.before",
                        line.location,
                        "Set events=['step.before'] or blocking=False.",
                    )
                )
        return problems
