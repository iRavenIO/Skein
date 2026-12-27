"""Plan problems of parallel scenarios: `IN PARALLEL` and `AFTER` (docs/20 · Parallel
scenarios). `P040`, reading an output without `AFTER`, is found with the other references."""

from __future__ import annotations

import difflib

from skein.model.feature import Feature, GoTo, Location, Run, Scenario, scenarios_of
from skein.model.plan import Problem
from skein.planner.graph import FRAME_KINDS, Graph

NOT_BEFORE = "P041"
TWICE = "P042"
LOOP = "P043"
NOT_BY_RUN = "P044"


def check_parallel(graph: Graph, feature: Feature) -> list[Problem]:
    marked = {
        s.name: s for s in feature.scenarios if s.parallel or s.after or s.once or s.otherwise
    }
    if not marked:
        return []
    looped = _loops(graph, feature)
    problems = [
        Problem(
            LOOP,
            f"the scenario {name!r} waits for itself: " + " after ".join(repr(n) for n in loop),
            marked[name].after_at,
            "Remove one AFTER of the loop.",
        )
        for name, loop in looped.items()
    ]
    for scenario in feature.scenarios:
        if scenario.after and scenario.name not in looped:
            problems += _after(graph, feature, scenario)
    return problems + _only_run(graph, feature, marked)


def _loops(graph: Graph, feature: Feature) -> dict[str, list[str]]:
    """Each scenario from which AFTER leads back to itself, with the way there. Reported once
    per loop, at its first scenario."""
    names = {s.name: [_target(graph, name) for name in s.after] for s in feature.scenarios}
    found: dict[str, list[str]] = {}
    reported: set[str] = set()

    def walk(start: str, way: list[str]) -> list[str] | None:
        for following in names.get(way[-1], []):
            if following == start:
                return [*way, start]
            if following not in way:
                loop = walk(start, [*way, following])
                if loop is not None:
                    return loop
        return None

    for scenario in feature.scenarios:
        if scenario.name in reported:
            continue
        loop = walk(scenario.name, [scenario.name])
        if loop is not None:
            found[scenario.name] = loop
            reported.update(loop)
    return found


def _target(graph: Graph, name: str) -> str:
    """The scenario an AFTER names: its own name, or the AS name of a RUN line."""
    if name in graph.first_line:
        return name
    for bound in graph.lines:
        if bound.ref_name == name and isinstance(bound.line.control, Run):
            return bound.line.control.target
    return name


def _after(graph: Graph, feature: Feature, scenario: Scenario) -> list[Problem]:
    problems = []
    at = scenario.after_at
    names = [s.name for s in feature.scenarios if s.parallel]
    for name in scenario.after:
        if _target(graph, name) not in graph.parallel:
            close = difflib.get_close_matches(name, names, n=1)
            hint = f"Did you mean {close[0]!r}?" if close else ""
            hint = hint or f"End the scenario {name!r} with IN PARALLEL, or remove its name here."
            message = f"AFTER names {name!r}, which is not a parallel scenario"
            problems.append(Problem(NOT_BEFORE, message, at, hint))
            continue
        for node, bound in enumerate(graph.lines):
            control = bound.line.control
            if not isinstance(control, Run) or control.target != scenario.name:
                continue
            runs = graph.runs_before(node, name)
            if not runs:
                problems.append(
                    Problem(
                        NOT_BEFORE,
                        f"{scenario.name!r} runs after {name!r}, but no line before this one "
                        f"in the same scenario runs {name!r}",
                        bound.line.location,
                        f"RUN [{_target(graph, name)}] before this line.",
                    )
                )
            elif len(runs) > 1:
                problems.append(
                    Problem(
                        TWICE,
                        f"AFTER names {name!r}, which runs more than once before line "
                        f"{bound.line.location.line}",
                        at,
                        "Give each RUN line an AS name, and write that name after AFTER.",
                    )
                )
    return problems


def _only_run(graph: Graph, feature: Feature, marked: dict[str, Scenario]) -> list[Problem]:
    """A marked scenario starts only through RUN; the RUN of a parallel one has no routes,
    because the scenario that called it has gone on when it ends."""
    problems: list[Problem] = []

    def wrong(target: str, location: Location | None, where: str) -> None:
        scenario = marked[target]
        if scenario.once is not None:
            has = "has ONCE"
        elif scenario.parallel or scenario.after:
            has = "ends with IN PARALLEL or AFTER"
        else:
            has = "ends with OTHERWISE"
        problems.append(
            Problem(
                NOT_BY_RUN,
                f"{target!r} {has}, so {where} cannot go to it",
                location,
                "Such a scenario runs only through RUN.",
            )
        )

    for edge in graph.edges:
        first = {graph.first_line[name]: name for name in marked if name in graph.first_line}
        target = first.get(edge.target)
        if target is None or edge.kind not in FRAME_KINDS or graph.is_parallel(edge.source):
            continue
        # A jump back to the start of the scenario the frame is in, as in a loop, is fine.
        if edge.kind != "next" and edge.source not in graph.frame_nodes(target):
            line = graph.lines[edge.source].line
            wrong(
                target, line.location, "a GO line" if isinstance(line.control, GoTo) else "a route"
            )
    handler = feature.background.handler
    if handler in marked:
        wrong(handler, feature.background.location, "the BACKGROUND handler")
    if feature.root is None and feature.scenarios and feature.scenarios[0].name in marked:
        wrong(feature.scenarios[0].name, feature.scenarios[0].location, "the start of the run")
    for scenario in scenarios_of(feature):
        for line in scenario.lines:
            if isinstance(line.control, Run) and line.control.target in graph.parallel:
                problems += [
                    Problem(
                        NOT_BY_RUN,
                        f"{line.control.target!r} is a parallel scenario, so its RUN line has "
                        "no ON routes: the lines below run while it does",
                        route.location,
                        "Write the route under the RUN of the scenario that names it in AFTER.",
                    )
                    for route in line.sublines.routes
                ]
    return problems
