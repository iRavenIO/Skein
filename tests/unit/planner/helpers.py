"""Build a graph and a plan from feature text, with one step per line."""

from __future__ import annotations

import re
from typing import Any, cast

from skein.kinds.scenario import ScenarioKind
from skein.kinds.start import StartKind
from skein.kinds.task import TaskKind
from skein.kinds.wait import WaitKind
from skein.kinds.watch import WatchKind
from skein.language.parser import parse
from skein.model.definitions import StepDef
from skein.model.feature import scenarios_of
from skein.model.plan import BoundLine
from skein.model.protocols import Kind
from skein.planner.bind import bind_line
from skein.planner.dataflow import PlanInfo
from skein.planner.graph import Graph, build_graph
from skein.planner.scopes import assign_keys, resolve_all
from skein.sdk.patterns import compile_pattern

KINDS: dict[str, Kind] = cast(
    dict[str, Kind],
    {
        kind.name: kind
        for kind in (StartKind(), TaskKind(), WaitKind(), WatchKind(), ScenarioKind())
    },
)
TABLE = {keyword: kind.name for kind in KINDS.values() for keyword in kind.keywords}

Outputs = dict[str, dict[str, str]]
Fields = dict[str, dict[str, Any]]


def _name(text: str, used: set[str]) -> str:
    bare = re.sub(r"\{[^}]*\}", " ", text)
    name = re.sub(r"\W+", "_", bare).strip("_").lower() or "step"
    while name in used:
        name += "_x"
    used.add(name)
    return name


def _pattern(text: str, type_name: str) -> str:
    counter = iter(range(99))
    return re.sub(r"\{[^}]*\}", lambda _: f"{{p{next(counter)}:{type_name}}}", text)


def build(
    text: str,
    outputs: Outputs | None = None,
    types: dict[str, str] | None = None,
    fields: Fields | None = None,
) -> tuple[Graph, PlanInfo]:
    """Parse a feature and bind every line to a step named after its words."""
    feature, problems = parse(text, TABLE)
    assert not problems and feature is not None, problems
    steps: dict[str, StepDef] = {}
    bound: list[BoundLine] = []
    used: set[str] = set()
    written = [line for scenario in scenarios_of(feature) for line in scenario.lines]
    for line in [*written, *feature.background.watch_lines]:
        if line.control is not None:
            result = bind_line(line, None)
        else:
            name = _name(line.text, used)
            pattern = _pattern(line.text, (types or {}).get(name, "str"))
            definition = StepDef(
                id=f"steps:{name}",
                keyword=line.keyword,
                kind=TABLE[line.keyword],
                pattern=pattern,
                name=name,
                description="Does the work.",
                params=compile_pattern(pattern).params,
                outputs=(outputs or {}).get(name, {}),
                **(fields or {}).get(name, {}),
            )
            steps[definition.id] = definition
            result = bind_line(line, definition)
        assert isinstance(result, BoundLine), result
        bound.append(result)
    keyed = assign_keys(feature, bound, build_graph(feature, bound))
    resolved, found = resolve_all(feature, keyed, build_graph(feature, keyed))
    return build_graph(feature, resolved), PlanInfo(feature, steps, resolution=tuple(found))


def node_of(graph: Graph, ref_name: str) -> int:
    return next(node for node, line in enumerate(graph.lines) if line.ref_name == ref_name)


def line_of(graph: Graph, ref_name: str) -> BoundLine:
    return graph.lines[node_of(graph, ref_name)]


def step_of(plan: PlanInfo, name: str) -> StepDef:
    return plan.steps[f"steps:{name}"]
