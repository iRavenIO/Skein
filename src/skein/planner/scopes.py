"""Scopes, keys and the resolution of references (docs/20 · Names and references)."""

from __future__ import annotations

import dataclasses
from collections import deque

from skein.model.binding import Binding, Cell, Literal, Reference, Table, Template
from skein.model.feature import ROOT, Feature, Location, Run, scenarios_of
from skein.model.plan import BoundLine, Problem
from skein.planner.bind import scenario_ref
from skein.planner.dataflow import line_references
from skein.planner.graph import CALL, FAIL, JUMP, NEXT, ROUTE, Graph

NO_PRODUCER = "D001"
UNKNOWN_LOOP_VARIABLE = "D006"
ONE_PART = "D011"
OTHER_SCENARIO = "D012"

# The edges a pass of an outline moves along: its own frame and the frames it calls.
PASS_EDGES = frozenset({NEXT, JUMP, ROUTE, FAIL, CALL})


def root_scope(feature: Feature) -> str:
    """The scenario whose lines are visible everywhere: the root, or the first scenario."""
    if feature.root is not None:
        return ROOT
    return feature.scenarios[0].name if feature.scenarios else ""


def key_of(name: str, scenario: str, root: str) -> str:
    """The key of a line's outputs in the run context: its name in the root scope,
    `<scenario>.<name>` in any other."""
    return name if scenario == root else f"{scenario_ref(scenario)}.{name}"


def assign_keys(feature: Feature, lines: list[BoundLine], graph: Graph) -> list[BoundLine]:
    """Set `BoundLine.key` on every line that has a name."""
    root = root_scope(feature)
    out = []
    for node, bound in enumerate(lines):
        if bound.ref_name:
            scope = graph.scenario_of[node] or root
            bound = dataclasses.replace(bound, key=key_of(bound.ref_name, scope, root))
        out.append(bound)
    return out


def loop_variables(feature: Feature, graph: Graph) -> dict[int, frozenset[str]]:
    """The `PER` variables a pass can be in at each line: those of every outline whose
    pass can reach it through `RUN`, `GO`, routes and local handlers. Never in the global
    handler."""
    found: dict[int, set[str]] = {}
    for scenario in feature.scenarios:
        start = graph.first_line.get(scenario.name)
        if not scenario.outline or scenario.per is None or start is None:
            continue
        seen = {start}
        queue = deque([start])
        while queue:
            node = queue.popleft()
            found.setdefault(node, set()).add(scenario.per.var)
            for edge in graph.out_edges(node):
                if edge.kind in PASS_EDGES and edge.target not in seen:
                    seen.add(edge.target)
                    queue.append(edge.target)
    handler = graph.handler
    return {
        node: frozenset(names)
        for node, names in found.items()
        if handler is None or graph.scenario_of[node] != handler
    }


class Resolver:
    """Turns the references of bound lines into references to keys."""

    def __init__(self, feature: Feature, lines: list[BoundLine], graph: Graph) -> None:
        self.feature, self.graph, self.lines = feature, graph, lines
        self.root = root_scope(feature)
        self.names: dict[str, dict[str, str]] = {}  # scenario -> line name -> key
        for node, bound in enumerate(lines):
            if bound.ref_name and bound.key:
                scope = graph.scenario_of[node] or self.root
                self.names.setdefault(scope, {}).setdefault(bound.ref_name, bound.key)
        self.snake = {scenario_ref(s.name): s.name for s in scenarios_of(feature)}
        self.variables = loop_variables(feature, graph)
        self.every_variable = {s.per.var for s in feature.scenarios if s.per is not None}
        self.problems: list[Problem] = []

    def resolve(self, ref: Reference, node: int) -> Reference | Problem:
        if ref.namespace in ("input", "config", "run"):
            return ref
        scope = self.graph.scenario_of[node] or self.root
        visible = self.variables.get(node, frozenset())
        parts = ref.path
        a = parts[0]
        optional = ref.optional
        if ref.namespace == "each":
            text = ".".join(parts)
            return Problem(
                UNKNOWN_LOOP_VARIABLE,
                f"{{each.{text}}} is no longer written",
                None,
                f"Write {{{text}}}.",
            )
        if len(parts) == 1:
            if a in visible:
                return Reference("each", parts, optional)
            if a in self.every_variable:
                return self._not_visible(a, parts, node)
            return Problem(
                ONE_PART,
                f"{{{a}}} is not a loop variable",
                None,
                "A reference reads {<line name>.<output>}; "
                f"{{{a}}} alone is only a PER variable.",
            )
        for where in (scope, self.root):
            key = self.names.get(where, {}).get(a)
            if key is not None:
                return Reference("ref", (key, *parts[1:]), optional)
        if a in visible:
            return Reference("each", parts, optional)
        scenario = self.snake.get(a)
        if scenario is not None:
            key = self.names.get(scenario, {}).get(parts[1])
            if key is not None:
                return Reference("ref", (key, *parts[2:]), optional)
            return Problem(
                NO_PRODUCER,
                f"scenario {scenario!r} has no line named {parts[1]!r}",
                None,
                "Lines of that scenario: "
                + (", ".join(sorted(self.names.get(scenario, {}))) or "none"),
            )
        if a in self.every_variable:
            return self._not_visible(a, parts, node)
        for scenario in sorted(self.names):
            if a in self.names[scenario] and scenario != scope:
                rest = ".".join(parts)
                return Problem(
                    OTHER_SCENARIO,
                    f"{a} is a line of the scenario {scenario!r}, not of this one",
                    None,
                    f"Write {{{scenario_ref(scenario)}.{rest}}}.",
                )
        return Problem(
            NO_PRODUCER,
            f"no line produces {a}",
            None,
            "Read an output of a line, named by AS or by the step name.",
        )

    def _not_visible(self, a: str, parts: tuple[str, ...], node: int) -> Problem:
        text = "{" + ".".join(parts) + "}"
        handler = self.graph.handler
        if handler is not None and self.graph.scenario_of[node] == handler:
            return Problem(
                UNKNOWN_LOOP_VARIABLE,
                f"the global handler cannot read {text}: {a} is a loop variable",
                None,
                "The handler runs outside every pass; read input, config or run.",
            )
        return Problem(
            UNKNOWN_LOOP_VARIABLE,
            f"{text} is not a loop variable here",
            None,
            "Read it in the outline that has PER [" + a + "], or in a scenario its pass reaches.",
        )

    def binding(self, binding: Binding, node: int) -> Binding:
        if isinstance(binding, Reference):
            return self._ref(binding, node)
        if isinstance(binding, Template):
            parts = tuple(
                self._ref(part, node) if isinstance(part, Reference) else part
                for part in binding.parts
            )
            return Template(parts)
        if isinstance(binding, Table):
            rows = tuple(tuple(self._cell(cell, node) for cell in row) for row in binding.rows)
            return Table(binding.header, rows)
        return binding

    def _cell(self, cell: Cell, node: int) -> Cell:
        resolved = self.binding(cell, node)
        assert not isinstance(resolved, Table)
        return resolved

    def _ref(self, ref: Reference, node: int) -> Reference:
        found = self.resolve(ref, node)
        if isinstance(found, Problem):
            at = self.lines[node].line.location
            self.problems.append(dataclasses.replace(found, location=at))
            # Left alone by the data-flow checks, which would report it a second time.
            return Reference("unresolved", ref.path, ref.optional)
        return found

    def bound(self, node: int) -> BoundLine:
        """The line with every reference resolved."""
        bound = self.lines[node]
        params = {name: self.binding(value, node) for name, value in bound.params.items()}
        control = bound.line.control
        if isinstance(control, Run):
            target = next((s for s in self.feature.scenarios if s.name == control.target), None)
            if target is not None and target.outline and target.per is not None:
                params["source"] = self._ref(target.per.source, node)
        return dataclasses.replace(bound, params=params)


def resolve_all(
    feature: Feature, lines: list[BoundLine], graph: Graph
) -> tuple[list[BoundLine], list[Problem]]:
    """Every line with its references resolved to keys, and the problems found."""
    resolver = Resolver(feature, lines, graph)
    resolved = [resolver.bound(node) for node in range(len(lines))]
    return _with_fields(feature, resolved), resolver.problems


def row_fields(feature: Feature, lines: list[BoundLine]) -> dict[str, dict[str, Location]]:
    """For each `PER` variable, the fields read as `{x.field}` anywhere, with the place of the
    first read of each (docs/20 · Indexing)."""
    variables = {s.per.var for s in feature.scenarios if s.per is not None}
    found: dict[str, dict[str, Location]] = {var: {} for var in variables}
    for bound in lines:
        for reference in line_references(bound):
            if reference.namespace == "each" and len(reference.path) >= 2:
                var, name = reference.path[0], reference.path[1]
                found.setdefault(var, {}).setdefault(name, bound.line.location)
    return found


def _with_fields(feature: Feature, lines: list[BoundLine]) -> list[BoundLine]:
    """Give each `RUN` line of an outline the fields its passes read, for the index job."""
    fields = row_fields(feature, lines)
    out = []
    for bound in lines:
        control = bound.line.control
        target = (
            next((s for s in feature.scenarios if s.name == control.target), None)
            if isinstance(control, Run)
            else None
        )
        if target is not None and target.outline and target.per is not None:
            wanted = [
                f"{name}@{where.file}:{where.line}"
                for name, where in fields.get(target.per.var, {}).items()
            ]
            bound = dataclasses.replace(bound, params={**bound.params, "fields": Literal(wanted)})
        out.append(bound)
    return out
