"""The scenario graph: lines, jumps and calls."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from skein.model.feature import ROOT, Fail, Feature, GoTo, Return, Run, scenarios_of
from skein.model.plan import BoundLine

NEXT = "next"
JUMP = "jump"
ROUTE = "route"
FAIL = "fail"
CALL = "call"
RETURN = "return"
HANDLER = "handler"

# A jump, a route and a local handler stay in the frame the line runs in, so they
# reach the same scenario ends as the line itself.
FRAME_KINDS = frozenset({NEXT, JUMP, ROUTE, FAIL})


@dataclass(frozen=True)
class Edge:
    source: int
    target: int
    kind: str
    # A `GO` or a route with `AT MOST N TIMES`: a cycle through it is bounded.
    capped: bool = False


@dataclass(frozen=True, eq=False)
class Graph:
    """Nodes are bound lines; edges are every way the engine moves between them."""

    lines: tuple[BoundLine, ...]
    scenario_of: tuple[str, ...]
    first_line: dict[str, int]
    edges: tuple[Edge, ...]
    entry: int | None = None
    handler: str | None = None
    entry_scenario: str = ""
    outlines: frozenset[str] = frozenset()  # scenarios whose passes keep their commits apart
    parallel: frozenset[str] = frozenset()  # scenarios that end with IN PARALLEL
    after: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # scenario -> its AFTER
    # Results of the walks below; the graph is built once and read many times.
    cache: dict[str, Any] = field(default_factory=dict, repr=False)

    def out_edges(self, node: int) -> tuple[Edge, ...]:
        return self._grouped("out", lambda edge: edge.source).get(node, ())

    def in_edges(self, node: int) -> tuple[Edge, ...]:
        return self._grouped("in", lambda edge: edge.target).get(node, ())

    def frame_nodes(self, scenario: str) -> frozenset[int]:
        """Every line that can run in a frame that started at this scenario."""
        key = f"frame:{scenario}"
        if key not in self.cache:
            start = self.first_line.get(scenario)
            seen: set[int] = set()
            queue = [start] if start is not None else []
            while queue:
                node = queue.pop()
                if node in seen:
                    continue
                seen.add(node)
                queue.extend(e.target for e in self.out_edges(node) if e.kind in FRAME_KINDS)
            self.cache[key] = frozenset(seen)
        nodes: frozenset[int] = self.cache[key]
        return nodes

    def frame_exits(self, scenario: str) -> frozenset[int]:
        """The lines after which such a frame ends and control returns to its caller."""
        return frozenset(node for node in self.frame_nodes(scenario) if self.ends_frame(node))

    def is_parallel(self, node: int) -> bool:
        """Whether the line runs a parallel scenario: the lines below it do not wait."""
        control = self.lines[node].line.control
        return isinstance(control, Run) and control.target in self.parallel

    def runs_before(self, node: int, name: str) -> list[int]:
        """The lines that may start the parallel scenario `name`, or the run of that AS name,
        before this line in the same frame."""
        return [
            other
            for other, bound in enumerate(self.lines)
            if self.is_parallel(other)
            and name in (bound.ref_name, getattr(bound.line.control, "target", None))
            and other != node
            and node in self._after(other)
        ]

    def _after(self, node: int) -> frozenset[int]:
        """The lines that can run after this one in its frame."""
        key = f"after:{node}"
        if key not in self.cache:
            seen: set[int] = set()
            queue = [e.target for e in self.out_edges(node) if e.kind in FRAME_KINDS]
            while queue:
                following = queue.pop()
                if following not in seen:
                    seen.add(following)
                    queue += [e.target for e in self.out_edges(following) if e.kind in FRAME_KINDS]
            self.cache[key] = frozenset(seen)
        nodes: frozenset[int] = self.cache[key]
        return nodes

    def ends_frame(self, node: int) -> bool:
        control = self.lines[node].line.control
        if isinstance(control, GoTo | Fail):
            return False
        return not any(edge.kind == NEXT for edge in self.out_edges(node))

    def _grouped(self, key: str, pick: Callable[[Edge], int]) -> dict[int, tuple[Edge, ...]]:
        if key not in self.cache:
            found: dict[int, list[Edge]] = {}
            for edge in self.edges:
                found.setdefault(pick(edge), []).append(edge)
            self.cache[key] = {node: tuple(items) for node, items in found.items()}
        grouped: dict[int, tuple[Edge, ...]] = self.cache[key]
        return grouped


def can_fail(line: BoundLine) -> bool:
    """A step line, a call and `FAIL` can fail; a jump and a return cannot."""
    return line.line.control is None or isinstance(line.line.control, Run | Fail)


def build_graph(feature: Feature, bound_lines: Sequence[BoundLine]) -> Graph:
    """Nodes in the order of `bound_lines`, edges for every move the engine can make."""
    node_of = {id(bound.line): node for node, bound in enumerate(bound_lines)}
    scenario_of = [""] * len(bound_lines)
    order: dict[str, list[int]] = {}
    first: dict[str, int] = {}
    for scenario in scenarios_of(feature):
        nodes = [node_of[id(line)] for line in scenario.lines if id(line) in node_of]
        for node in nodes:
            scenario_of[node] = scenario.name
        order[scenario.name] = nodes
        if nodes:
            first[scenario.name] = nodes[0]

    edges: list[Edge] = []
    calls: list[tuple[int, str]] = []

    def jump(source: int, target: str, kind: str, capped: bool = False) -> None:
        # An unknown target has no edge; the plan checks (K004) report it.
        if target in first:
            edges.append(Edge(source, first[target], kind, capped))

    handler = feature.background.handler
    for scenario in scenarios_of(feature):
        nodes = order[scenario.name]
        for position, node in enumerate(nodes):
            line = bound_lines[node].line
            control = line.control
            following = nodes[position + 1] if position + 1 < len(nodes) else None
            if isinstance(control, GoTo):
                jump(node, control.target, JUMP, control.cap is not None)
            elif isinstance(control, Run):
                jump(node, control.target, CALL)
                calls.append((node, control.target))
            if following is not None and not isinstance(control, GoTo | Return | Fail):
                edges.append(Edge(node, following, NEXT))
            for route in line.sublines.routes:
                if route.condition.kind == "failed":
                    jump(node, route.target, FAIL)
                else:
                    jump(node, route.target, ROUTE, route.cap is not None)
            if handler and scenario.name != handler and can_fail(bound_lines[node]):
                jump(node, handler, HANDLER)

    entry_scenario = (
        ROOT if feature.root else (feature.scenarios[0].name if feature.scenarios else "")
    )
    entry = first.get(entry_scenario)
    outlines = frozenset(s.name for s in feature.scenarios if s.outline)
    graph = Graph(
        tuple(bound_lines),
        tuple(scenario_of),
        first,
        tuple(edges),
        entry,
        handler,
        entry_scenario,
        outlines,
        frozenset(s.name for s in feature.scenarios if s.parallel),
        {s.name: s.after for s in feature.scenarios if s.after},
    )
    returns = tuple(
        Edge(exit_node, node, RETURN)
        for node, target in calls
        for exit_node in sorted(graph.frame_exits(target))
    )
    return Graph(
        graph.lines,
        graph.scenario_of,
        first,
        graph.edges + returns,
        entry,
        handler,
        entry_scenario,
        graph.outlines,
        graph.parallel,
        graph.after,
    )
