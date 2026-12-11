"""Shared parts of the kinds."""

from skein.model.definitions import CapabilityDef, StepDef
from skein.model.feature import Line
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Outcome


class BaseKind:
    name = ""
    keywords: tuple[str, ...] = ()

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        if self.name != "watch" and line in plan.feature.background.watch_lines:
            return [
                Problem(
                    "K001",
                    "only WATCH lines may appear in Background",
                    line.location,
                    "Move this line into a scenario.",
                )
            ]
        return []

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        raise NotImplementedError(f"the {self.name} kind cannot execute yet")


def capabilities(line: Line, definition: StepDef | None, plan: PlanView) -> list[CapabilityDef]:
    found = []
    if definition is not None:
        for driver, names in definition.drivers.items():
            binding = line.sublines.with_drivers.get(driver, driver)
            contract = plan.contracts.get(binding)
            if contract is not None:
                for name in names:
                    cap = contract.capability(name)
                    if cap is not None:
                        found.append(cap)
    return found
