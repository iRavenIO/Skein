"""Scopes, keys and the resolution of references (docs/20 · Names and references)."""

from __future__ import annotations

import dataclasses
from collections import deque

from skein.builtin.pick import PICK_ID
from skein.model.binding import Binding, Cell, Literal, Reference, Table, Template
from skein.model.feature import ROOT, Feature, Location, Run, Scenario, input_key, scenarios_of
from skein.model.plan import BoundLine, Problem, every_line
from skein.planner.bind import scenario_ref
from skein.planner.dataflow import line_references
from skein.planner.graph import CALL, FAIL, JUMP, NEXT, ROUTE, Graph

NO_PRODUCER = "D001"
UNKNOWN_LOOP_VARIABLE = "D006"
ONE_PART = "D011"
OTHER_SCENARIO = "D012"
NOT_AN_INPUT = "D015"
# The namespaces that every scope reads. `failure` is one only on the line `OTHERWISE`, where
# planner/otherwise.py sets it.
OUTSIDE = ("input", "config", "run", "last", "failure")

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
        # The lines of `pick`: `{name}` alone reads their one value.
        self.picks = {bound.key for bound in lines if bound.step_id == PICK_ID}
        self.with_needs = {s.name: s for s in feature.scenarios if s.needs is not None}
        self.problems: list[Problem] = []

    def resolve(self, ref: Reference, node: int | None) -> Reference | Problem:
        """`node` is the line that reads, or None for the `GO` of the global handler."""
        if ref.namespace in OUTSIDE:
            return ref
        scope = self.root if node is None else self.graph.scenario_of[node] or self.root
        visible = self.variables.get(node, frozenset()) if node is not None else frozenset()
        if scope in self.with_needs and node is not None:
            return self._with_needs(ref, self.with_needs[scope])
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
            for where in (scope, self.root):
                key = self.names.get(where, {}).get(a)
                if key is not None and key in self.picks:
                    return Reference("ref", (key, "value"), optional)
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
            "{failure.step}, {failure.reason} and {failure.message} are read on the line OTHERWISE."
            if a == "failure"
            else "Read an output of a line, named by AS or by the step name.",
        )

    def _with_needs(self, ref: Reference, scenario: Scenario) -> Reference | Problem:
        """A scenario with `NEEDS` reads its inputs, its own lines and its own `PER` variable."""
        assert scenario.needs is not None
        a, *rest = ref.path
        if ref.namespace == "ref" and a in scenario.needs.names:
            return Reference("each", (input_key(scenario.name, a), *rest), ref.optional)
        if ref.namespace == "ref" and scenario.per is not None and a == scenario.per.var:
            return Reference("each", ref.path, ref.optional)
        own = self.names.get(scenario.name, {})
        if ref.namespace == "ref" and self.snake.get(a) == scenario.name and rest:
            a, *rest = rest  # `{<this scenario>.<line>.<output>}`
        if ref.namespace == "ref" and a in own:
            if rest:
                return Reference("ref", (own[a], *rest), ref.optional)
            if own[a] in self.picks:
                return Reference("ref", (own[a], "value"), ref.optional)
        return Problem(
            NOT_AN_INPUT,
            f"{{{'.'.join(ref.path)}}} is neither an input nor a line of the scenario "
            f"{scenario.name!r}, which has NEEDS {scenario.needs.sentence}",
            None,
            "Add it to the NEEDS line and give it in each call. A scenario with NEEDS reads its "
            "inputs, its own lines, {input.…}, {config.…} and {run.…}.",
        )

    def _not_visible(self, a: str, parts: tuple[str, ...], node: int | None) -> Problem:
        text = "{" + ".".join(parts) + "}"
        handler = self.graph.handler
        if node is None or (handler is not None and self.graph.scenario_of[node] == handler):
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

    def binding(self, binding: Binding, node: int | None) -> Binding:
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

    def _cell(self, cell: Cell, node: int | None) -> Cell:
        resolved = self.binding(cell, node)
        assert not isinstance(resolved, Table)
        return resolved

    def _ref(self, ref: Reference, node: int | None) -> Reference:
        found = self.resolve(ref, node)
        if isinstance(found, Problem):
            background = self.feature.background.location
            at = self.lines[node].line.location if node is not None else background
            self.problems.append(dataclasses.replace(found, location=at))
            # Left alone by the data-flow checks, which would report it a second time.
            return Reference("unresolved", ref.path, ref.optional)
        return found

    def bound(self, node: int) -> BoundLine:
        """The line with every reference resolved."""
        bound = self.lines[node]
        params = {name: self.binding(value, node) for name, value in bound.params.items()}
        given = {name: self.binding(value, node) for name, value in bound.given.items()}
        once = self.binding(bound.once, node) if bound.once is not None else None
        title = self._title_once(node)
        control = bound.line.control
        if isinstance(control, Run):
            target = next((s for s in self.feature.scenarios if s.name == control.target), None)
            if target is not None and target.outline and target.per is not None:
                params["source"] = self._source(target, given, node)
        return dataclasses.replace(
            bound,
            params=params,
            given=given,
            once=once,
            scenario_once=title,
            otherwise=self._otherwise(node, bound.otherwise),
            scenario_otherwise=self._otherwise(node, bound.scenario_otherwise),
        )

    def _otherwise(self, node: int, instead: BoundLine | None) -> BoundLine | None:
        """An `OTHERWISE`, which reads in the scope of the line it comes with."""
        if instead is None:
            return None
        known = len(self.problems)
        params = {name: self.binding(value, node) for name, value in instead.params.items()}
        self.problems[known:] = [
            dataclasses.replace(problem, location=instead.line.location)
            for problem in self.problems[known:]
        ]
        return dataclasses.replace(instead, params=params)

    def _title_once(self, node: int) -> Binding | None:
        """The value of `ONCE` under the title of the scenario that starts with this line. It is
        read where the scenario starts, so in the scope of its first line."""
        for scenario in self.feature.scenarios:
            once = scenario.once
            if once is None or once.reference is None:
                continue
            if self.graph.first_line.get(scenario.name) == node:
                known = len(self.problems)
                value = self.binding(once.reference, node)
                self.problems[known:] = [
                    dataclasses.replace(problem, location=once.location or scenario.location)
                    for problem in self.problems[known:]
                ]
                return value
        return None

    def _source(self, outline: Scenario, given: dict[str, Binding], node: int) -> Binding:
        """The source of an outline, read where its `RUN` line stands. An outline with
        `NEEDS` can only read what that line gives, the inputs and the config."""
        assert outline.per is not None
        source = outline.per.source
        if outline.needs is None or source.namespace in OUTSIDE:
            return self._ref(source, node)
        name, *rest = source.path
        value = given.get(name) if source.namespace == "ref" else None
        if value is None and name in outline.needs.names:
            return Reference("unresolved", source.path)  # the call is wrong: P046
        if isinstance(value, Reference):
            return Reference(
                value.namespace, (*value.path, *rest), value.optional or source.optional
            )
        if value is not None and not rest:
            return value
        self.problems.append(
            Problem(
                NOT_AN_INPUT,
                f"{{{'.'.join(source.path)}}} is not an input of the scenario {outline.name!r}, "
                f"which has NEEDS {outline.needs.sentence}",
                outline.per.location,
                "Add it to the NEEDS line and give it in each RUN.",
            )
        )
        return Reference("unresolved", source.path)


def resolve_all(
    feature: Feature, lines: list[BoundLine], graph: Graph
) -> tuple[list[BoundLine], list[Problem]]:
    """Every line with its references resolved to keys, and the problems found."""
    resolver = Resolver(feature, lines, graph)
    resolved = [resolver.bound(node) for node in range(len(lines))]
    return _with_fields(feature, resolved), resolver.problems


def resolve_handler(
    feature: Feature, lines: list[BoundLine], graph: Graph, given: dict[str, Binding]
) -> tuple[dict[str, Binding], list[Problem]]:
    """What the global handler gives to its scenario. It runs outside every pass, so it reads
    the lines of the root scope, and those of a scenario by that scenario's name."""
    resolver = Resolver(feature, lines, graph)
    return {name: resolver.binding(value, None) for name, value in given.items()}, resolver.problems


def row_fields(feature: Feature, lines: list[BoundLine]) -> dict[str, dict[str, Location]]:
    """For each `PER` variable, the fields read as `{x.field}` anywhere, with the place of the
    first read of each (docs/20 · Indexing)."""
    variables = {s.per.var for s in feature.scenarios if s.per is not None}
    found: dict[str, dict[str, Location]] = {var: {} for var in variables}
    for bound in every_line(lines):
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
