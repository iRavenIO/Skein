"""The `WITH` lines of a step line: which binding each driver of the step gets (docs/20 ·
`WITH`)."""

from __future__ import annotations

from collections.abc import Mapping

from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Line, With
from skein.model.plan import Problem
from skein.sdk.using import match_using

WITH_TWICE = "S037"
NOT_BOUND = "P015"
NO_DRIVER = "P045"


def choose(
    line: Line,
    step: StepDef,
    contracts: Mapping[str, DriverDef],
) -> tuple[dict[str, str], list[Problem]]:
    """Driver -> binding, from every `WITH` line of the line."""
    chosen: dict[str, str] = {}
    problems: list[Problem] = []
    for item in line.sublines.withs:
        found = _one(item, step, contracts)
        if isinstance(found, Problem):
            problems.append(found)
            continue
        for driver, binding in found.items():
            if driver in chosen:
                problems.append(
                    Problem(
                        WITH_TWICE,
                        f"two WITH lines give a binding to the driver {driver}: "
                        f"{chosen[driver]} and {binding}",
                        item.location,
                        "Keep one binding per driver.",
                    )
                )
            else:
                chosen[driver] = binding
    return chosen, problems


def _one(
    item: With,
    step: StepDef,
    contracts: Mapping[str, DriverDef],
) -> dict[str, str] | Problem:
    for name in item.names:
        if name not in contracts:
            return Problem(
                NOT_BOUND,
                f"driver {name} is not bound in skein.toml",
                item.location,
                f"WITH names a binding: add a [drivers.{name}] table, or write one of "
                f"{', '.join(sorted(contracts)) or 'none'}.",
            )
    if len(item.names) > 1:
        return _several(item, step, contracts)
    (name,) = item.names
    fitting = [driver for driver in step.drivers if _fits(driver, step, contracts[name], contracts)]
    if len(fitting) == 1:
        return {fitting[0]: name}
    what = "no driver" if not fitting else f"more than one driver ({', '.join(fitting)})"
    return Problem(
        NO_DRIVER,
        f"{name} is a {_short(contracts[name])}, and {what} of the step {step.name} asks for one",
        item.location,
        f"Drivers of this step: {_drivers(step, contracts)}.",
    )


def _several(
    item: With, step: StepDef, contracts: Mapping[str, DriverDef]
) -> dict[str, str] | Problem:
    """Each binding goes to the driver that the `using` sentence of the step names there."""
    if not step.using:
        return Problem(
            NO_DRIVER,
            f"this WITH line names {len(item.names)} bindings, and the step {step.name} has no "
            "sentence (using=) that says which driver gets which",
            item.location,
            "Write one WITH line per binding, or give the step a `using` sentence.",
        )
    found = match_using(step.using, item.text, item.names)
    if found is None:
        return Problem(
            NO_DRIVER,
            f"this WITH line does not read as the step {step.name} asks",
            item.location,
            f"Write: WITH {step.using}, with a binding in each [ ].",
        )
    for driver, name in found.items():
        if not _fits(driver, step, contracts[name], contracts):
            return Problem(
                NO_DRIVER,
                f"{name} is a {_short(contracts[name])}, which the driver {driver} of the step "
                f"{step.name} does not take",
                item.location,
                f"Drivers of this step: {_drivers(step, contracts)}.",
            )
    return found


def _fits(
    driver: str, step: StepDef, contract: DriverDef, contracts: Mapping[str, DriverDef]
) -> bool:
    """Whether the driver of the step asks for this contract: that of the project's binding
    of the driver's name. A name that the project does not bind, such as `writer`, asks for
    any contract that has what the step calls."""
    asked = contracts.get(driver)
    if asked is not None:
        return asked.name == contract.name
    return all(contract.capability(name) is not None for name in step.drivers[driver])


def _drivers(step: StepDef, contracts: Mapping[str, DriverDef]) -> str:
    found = []
    for driver, capabilities in step.drivers.items():
        asked = contracts.get(driver)
        needs = _short(asked) if asked is not None else "any with " + ", ".join(capabilities)
        found.append(f"{driver} ({needs})")
    return ", ".join(found) or "none"


def _short(contract: DriverDef) -> str:
    return contract.name.rsplit(":", 1)[-1]
