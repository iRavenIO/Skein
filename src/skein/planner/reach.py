"""The lines a run can execute (docs/17 · When they are resolved): its settings are
resolved for these lines only."""

from __future__ import annotations

from collections.abc import Collection

from skein.model.feature import Run
from skein.model.plan import Plan, every_line
from skein.planner.graph import CALL, Graph, build_graph


def reachable_lines(
    plan: Plan, *, start_lines: Collection[int] | None = None, stop: int | None = None
) -> set[int]:
    """The numbers of the lines the run can execute from its entry, or from `start_lines`
    (`rerun --from`, a resumed run: one line for each open branch): every route, `GO`, `RUN`
    and handler counts as taken, and after `stop` (the line of `--to`) nothing runs. Watch
    lines can run at any time. A line comes with its `OTHERWISE`, and a call with those that
    take its failure. When unsure, a line is reachable."""
    graph = build_graph(plan.feature, plan.lines)
    numbers = [bound.line.location.line for bound in plan.lines]
    everything = {bound.line.location.line for bound in every_line(plan.lines)}
    if start_lines is None:
        queue = [graph.entry] if graph.entry is not None else []
    else:
        queue = [node for node, number in enumerate(numbers) if number in start_lines]
        if not everything.issuperset(start_lines):
            return everything
    if not queue:
        return everything
    seen: set[int] = set()
    settling: set[int] = set()  # the first lines of the scenarios whose OTHERWISE can run
    while queue or (queue := _after_failure(graph, seen, settling)):
        node = queue.pop()
        if node in seen:
            continue
        seen.add(node)
        # The run pauses once the stop line has run; a RUN line has run after its call.
        queue.extend(
            edge.target
            for edge in graph.out_edges(node)
            if numbers[node] != stop or edge.kind == CALL
        )
    watching = {line.location.line for line in plan.feature.background.watch_lines}
    reached = [*every_line(plan.lines[node] for node in seen)]
    ends = (plan.lines[node].scenario_otherwise for node in settling)
    reached += [bound for bound in ends if bound is not None]
    return {bound.line.location.line for bound in reached} | watching


def _after_failure(graph: Graph, seen: set[int], settling: set[int]) -> list[int]:
    """The `RUN` lines not yet in `seen` that can go on after a failure in the scenario they
    called, because the line or the scenario has an `OTHERWISE`. Adds to `settling`."""
    found = []
    for scenario, first in graph.first_line.items():
        if not seen & graph.frame_nodes(scenario):
            continue
        settles = graph.lines[first].scenario_otherwise is not None
        if settles:
            settling.add(first)
        found += [
            node
            for node, bound in enumerate(graph.lines)
            if node not in seen
            and isinstance(bound.line.control, Run)
            and bound.line.control.target == scenario
            and (settles or bound.otherwise is not None)
        ]
    return found
