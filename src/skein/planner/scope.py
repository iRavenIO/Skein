"""The names a reference may use at one position of a flow (docs/11 · The scope at a
line). It is for editors, so a flow that is not finished has a scope too."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from skein.builtin.rows import fields_of
from skein.language.parser import parse
from skein.model.feature import ROOT, Feature, Run, Scenario, scenarios_of
from skein.model.plan import BoundLine
from skein.model.settings import SettingDef, leaves
from skein.planner.dataflow import (
    RUN_FACTS,
    PlanInfo,
    after_failure,
    name_returns,
    produced_by,
    run_outputs,
    states_in,
)
from skein.planner.graph import Graph, build_graph
from skein.planner.outline import known_value
from skein.planner.plan import bind_lines
from skein.planner.scopes import assign_keys, loop_variables, resolve_all, root_scope
from skein.registry import Registry
from skein.sdk.values import is_uri

INPUT = re.compile(r"\{input\.([A-Za-z_]\w*)")


@dataclass(frozen=True)
class Name:
    """A line whose outputs can be read as `{<name>.<output>}`."""

    name: str
    line: int
    outputs: dict[str, str]
    always: bool  # produced on every path to this position; else write `?`
    # The codes its step names, for `ON [<code>]`. Not in the JSON when there are none.
    codes: tuple[str, ...] = field(default=(), metadata={"omit_default": True})


@dataclass(frozen=True)
class LoopVariable:
    """A `PER` variable. `fields` are known when its list is a file or a value of the
    project's config, else None."""

    name: str
    fields: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ConfigKey:
    name: str
    type: str


@dataclass(frozen=True)
class ScenarioName:
    name: str
    line: int
    outline: bool


@dataclass(frozen=True)
class StopName:
    """A line that `--to` accepts: by its number, or by its key."""

    line: int
    key: str | None


@dataclass(frozen=True)
class Scope:
    names: tuple[Name, ...] = ()
    loop_variables: tuple[LoopVariable, ...] = ()
    inputs: tuple[str, ...] = ()
    config: tuple[ConfigKey, ...] = ()
    scenarios: tuple[ScenarioName, ...] = ()
    stops: tuple[StopName, ...] = ()
    # The line of the first syntax error: that line and those after it are not read.
    partial_from: int | None = None
    # The inputs of the scenario, from its `NEEDS`: each is read as `{<name>}`.
    needs: tuple[str, ...] = ()


@dataclass
class _Draft:
    feature: Feature
    graph: Graph
    info: PlanInfo
    text: list[str] = field(default_factory=list)


def scope_at(
    text: str,
    path: str,
    line: int,
    column: int,
    registry: Registry,
    defs: tuple[SettingDef, ...] = (),
    inputs: Mapping[str, Any] | None = None,
) -> Scope:
    """What can be read at `line` and `column`, both from 1. A position on a line of the
    flow, or on one that continues it, is before that line; on an empty line, a column
    further in than the line above continues it."""
    lines = text.splitlines()
    model, problems = parse(text, registry.keyword_table(), path)
    partial = min((p.location.line for p in problems if p.location), default=None)
    if partial is not None:
        kept = "\n".join(lines[: partial - 1]) + "\n"
        model, _ = parse(kept, registry.keyword_table(), path)
    names = tuple(dict.fromkeys(INPUT.findall(text)))
    config = tuple(_config(registry.config.config, defs))
    if model is None:
        return Scope(inputs=names, config=config, partial_from=partial)
    bound, steps, _ = bind_lines(model, registry)
    bound = assign_keys(model, bound, build_graph(model, bound))
    bound, _ = resolve_all(model, bound, build_graph(model, bound))
    graph = build_graph(model, name_returns(build_graph(model, bound)))
    draft = _Draft(
        model, graph, PlanInfo(model, steps, registry.config.config, inputs or {}), lines
    )
    scenario = _scenario_at(model, line)
    found: tuple[Name, ...] = ()
    variables: tuple[LoopVariable, ...] = ()
    if scenario is not None:
        node, after = _node_at(draft, scenario, line, column)
        instead = line <= len(lines) and lines[line - 1].split()[:1] == ["OTHERWISE"]
        found = tuple(_names(draft, scenario, node, after, instead))
        if instead:  # there `failure` is always the failure, also beside a line of that name
            failure = Name("failure", line, dict.fromkeys(RUN_FACTS["failure"], "str"), True)
            found = (*(name for name in found if name.name != "failure"), failure)
        variables = tuple(_variables(draft, scenario, node, registry.root))
    watchers = {id(item) for item in model.background.watch_lines}
    return Scope(
        found,
        variables,
        names,
        config,
        tuple(
            ScenarioName(s.name, s.location.line, s.outline)
            for s in model.scenarios
            if s.name != ROOT
        ),
        tuple(
            StopName(item.line.location.line, item.key)
            for item in graph.lines
            if (item.line.control is None or isinstance(item.line.control, Run))
            and id(item.line) not in watchers
        ),
        partial,
        scenario.needs.names if scenario is not None and scenario.needs is not None else (),
    )


def _scenario_at(feature: Feature, line: int) -> Scenario | None:
    """The scenario the line is in. Its first line counts when the scenario is the root."""
    found = None
    for scenario in sorted(scenarios_of(feature), key=lambda s: s.location.line):
        if scenario.location.line <= line or found is None and scenario.name == ROOT:
            found = scenario
    return found


def _node_at(draft: _Draft, scenario: Scenario, line: int, column: int) -> tuple[int | None, bool]:
    """The last line of the scenario at or above the position, and whether the position is
    after it. None before the first line."""
    nodes = sorted(
        (
            node
            for node, scope in enumerate(draft.graph.scenario_of)
            if scope == scenario.name and draft.graph.lines[node].line.location.line <= line
        ),
        key=lambda node: draft.graph.lines[node].line.location.line,
    )
    if not nodes:
        return None, False
    at = draft.graph.lines[nodes[-1]].line.location
    text = draft.text[line - 1] if line <= len(draft.text) else ""
    start = len(text) - len(text.lstrip()) + 1 if text.strip() else column
    return nodes[-1], line > at.line and start <= at.column


def _names(
    draft: _Draft, scenario: Scenario, node: int | None, after: bool, instead: bool
) -> Iterable[Name]:
    graph = draft.graph
    states = states_in(graph, scenario.name)
    if instead and after and scenario.name != ROOT:  # it is for the scenario, not for a line
        definite, possible = after_failure(graph, scenario.name)
    elif node is None:
        first = graph.first_line.get(scenario.name)
        definite, possible = states.get(first, _NOTHING) if first is not None else _NOTHING
    else:
        definite, possible = states.get(node, _NOTHING)
        if after:
            more, maybe = produced_by(graph, node)
            definite, possible = definite | more, possible | maybe
    root = root_scope(draft.feature)
    for at, bound in enumerate(graph.lines):
        if bound.key is None or bound.ref_name is None or bound.key not in possible:
            continue
        if scenario.needs is not None and graph.scenario_of[at] != scenario.name:
            continue  # it reads its inputs and its own lines
        own = graph.scenario_of[at] in (scenario.name, root)
        yield Name(
            bound.ref_name if own else bound.key,
            bound.line.location.line,
            _outputs(draft, bound),
            bound.key in definite,
            _codes(draft, bound),
        )


_NOTHING: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset())


def _outputs(draft: _Draft, bound: BoundLine) -> dict[str, str]:
    if isinstance(bound.line.control, Run):
        return run_outputs(draft.graph, bound)
    step = draft.info.steps.get(bound.step_id or "")
    return dict(step.outputs) if step is not None else {}


def _codes(draft: _Draft, bound: BoundLine) -> tuple[str, ...]:
    step = draft.info.steps.get(bound.step_id or "")
    return tuple(name for _, name in sorted(step.codes.items())) if step is not None else ()


def _variables(
    draft: _Draft, scenario: Scenario, node: int | None, root: Path
) -> Iterable[LoopVariable]:
    visible = {scenario.per.var} if scenario.per is not None else set()
    if node is not None and scenario.needs is None:
        visible |= loop_variables(draft.feature, draft.graph).get(node, frozenset())
    for other in draft.feature.scenarios:
        per = other.per
        if per is None or per.var not in visible:
            continue
        visible.discard(per.var)
        whole = per.chunk is None and (per.batch or 1) == 1
        value = known_value(draft.info, per.source)
        yield LoopVariable(per.var, _fields(value, root) if whole else None)


def _fields(value: Any, root: Path) -> tuple[str, ...] | None:
    """The fields of an item: the keys of the first one, or the header of a list file."""
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return tuple(str(key) for key in value[0])
    if not isinstance(value, str) or is_uri(value):
        return None
    return fields_of(root / value)


def _config(values: Mapping[str, Any], defs: tuple[SettingDef, ...]) -> Iterable[ConfigKey]:
    if defs:
        return [ConfigKey(".".join(path), item.type) for path, item in leaves(defs)]
    return _written(values, "")


def _written(values: Mapping[str, Any], prefix: str) -> Iterable[ConfigKey]:
    for name, value in values.items():
        if isinstance(value, Mapping):
            yield from _written(value, f"{prefix}{name}.")
        else:
            yield ConfigKey(prefix + name, type(value).__name__)
