"""The `using` sentence of a step: which driver gets which binding of a `WITH` line (docs/05 ·
Two drivers of one contract)."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping

from skein.model.binding import Reference
from skein.model.definitions import DriverDef, StepDef
from skein.sdk.patterns import compile_pattern

_NAME = re.compile(r"\[([^\[\]]*)\]")


def drivers_in(sentence: str) -> tuple[str, ...]:
    """The drivers a `using` sentence names, in order."""
    return tuple(_NAME.findall(sentence))


def check_using(sentence: str, drivers: Collection[str]) -> None:
    """Raise a `ValueError` that says what is wrong with the sentence."""
    names = drivers_in(sentence)
    if not names or "{" in sentence or "}" in sentence:
        raise ValueError("write a sentence with the name of each driver in [ ]")
    if unknown := [name for name in names if name not in drivers]:
        raise ValueError(f"{', '.join(unknown)} is not in `drivers`")
    compile_pattern(_NAME.sub(r"{\1}", sentence))  # a name twice, or two names without words


def match_using(sentence: str, text: str, bindings: tuple[str, ...]) -> dict[str, str] | None:
    """Driver -> binding, for the text of a `WITH` line and the names in its marks. Its words
    are matched as those of a step line; None when they differ."""
    numbers = iter(range(len(bindings)))
    line = _NAME.sub(lambda _: f"{{b{next(numbers)}}}", text)
    found = compile_pattern(_NAME.sub(r"{\1}", sentence)).match(line)
    if found is None or not all(isinstance(value, Reference) for value in found.values()):
        return None
    if len(found) != len(bindings):
        return None
    return {
        driver: bindings[int(value.path[0][1:])]
        for driver, value in found.items()
        if isinstance(value, Reference)
    }


def contracts_for(
    step: StepDef, driver: str, contracts: Mapping[str, DriverDef]
) -> list[DriverDef]:
    """The contracts a driver of the step may be: the one of its name; for a driver that only
    the `using` sentence names, as `writer`, each that has the capabilities the step calls."""
    if driver in contracts:
        return [contracts[driver]]
    if driver not in drivers_in(step.using):
        return []
    called = step.drivers[driver]
    found = {c.name: c for c in contracts.values() if all(c.capability(name) for name in called)}
    return list(found.values())
