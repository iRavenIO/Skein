"""The calls of a scenario with `NEEDS`: which value each input gets (docs/20 · `NEEDS`)."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from skein.language.marks import needs_words
from skein.model.binding import Binding, Literal
from skein.model.feature import Feature, Given, GoTo, Location, Needs, Run, scenarios_of
from skein.model.plan import BoundLine, Problem, route_input

BAD_CALL = "P046"


def bind_given(
    feature: Feature, lines: Sequence[BoundLine]
) -> tuple[list[BoundLine], list[Problem]]:
    """The lines with the values they give to the scenarios they go to."""
    needs = {s.name: s.needs for s in feature.scenarios if s.needs is not None}
    problems: list[Problem] = []
    out = []
    for bound in lines:
        line, given = bound.line, dict[str, Binding]()
        if isinstance(line.control, Run | GoTo) and line.control.target in needs:
            target = line.control.target
            given |= _match(target, needs[target], line.control.given, line.location, problems)
        for number, route in enumerate(line.sublines.routes):
            if route.target in needs:
                found = _match(
                    route.target, needs[route.target], route.given, route.location, problems
                )
                given |= {route_input(number, name): value for name, value in found.items()}
        out.append(dataclasses.replace(bound, given=given) if given else bound)
    return out, problems


def bind_handler(feature: Feature) -> tuple[dict[str, Binding], list[Problem]]:
    """What the `GO` line of the global handler gives."""
    problems: list[Problem] = []
    background = feature.background
    for scenario in feature.scenarios:
        if scenario.name == background.handler and scenario.needs is not None:
            at = background.location or scenario.location
            given = _match(scenario.name, scenario.needs, background.handler_given, at, problems)
            return given, problems
    return {}, problems


def check_start(feature: Feature) -> list[Problem]:
    """A run cannot start in a scenario with `NEEDS`: no call gives its inputs."""
    first = next(iter(scenarios_of(feature)), None)
    if first is None or first.needs is None:
        return []
    return [
        Problem(
            BAD_CALL,
            f"the run starts with the scenario {first.name!r}, so nothing gives its inputs",
            first.needs.location or first.location,
            "Read {input.<name>} in it, or call it from another scenario.",
        )
    ]


def _match(
    target: str, needs: Needs, given: Given | None, at: Location, problems: list[Problem]
) -> dict[str, Binding]:
    values = given.values if given is not None else ()
    count = len(needs.names)
    if len(values) != count:
        what = f"gives {len(values) or 'no'} value{'s' * (len(values) > 1)}"
        problem = f"{what}, and it takes {count}"
    elif count > 1 and given is not None and given.words != needs_words(needs):
        problem = "does not read as its NEEDS line"
    else:
        return {
            name: Literal(value) if isinstance(value, str) else value
            for name, value in zip(needs.names, values, strict=True)
        }
    problems.append(
        Problem(
            BAD_CALL,
            f"this call of {target!r} {problem}",
            at,
            f"The scenario has NEEDS {needs.sentence}. Write each value after [{target}] as a "
            "{reference} or a text in double quotes.",
        )
    )
    return {}
