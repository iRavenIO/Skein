"""The parts of a flow, one for each job of a CI (docs/21 · A run in parts)."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from skein.api.flow_secrets import flow_secrets
from skein.api.together import apart, job_lines, neighbours, places, together_problems
from skein.model.feature import Location
from skein.model.plan import BoundLine, Plan, Problem, every_line
from skein.model.serialize import to_json
from skein.planner.checks import MISSING_INPUT, MISSING_VARIABLE
from skein.planner.graph import CALL, RETURN, Graph, build_graph
from skein.storage.once import RECORD_ONCE_ID

if TYPE_CHECKING:
    from skein.api.skein import Skein


@dataclass(frozen=True)
class Part:
    """One job: it runs the flow up to and with its stop line."""

    key: str  # the key of the stop line, or `line-<n>`
    line: int  # the stop line
    to: str  # what `--to` takes for it
    title: str  # the sentences of the lines that the part joins
    requires: tuple[str, ...] = ()  # the tags of the lines that can run in the job
    secrets: tuple[str, ...] = ()  # the variables that hold their secrets
    needs_store: bool = False  # records of ONCE or `{last.…}` outlive the pipeline


@dataclass(frozen=True)
class Parts:
    parts: tuple[Part, ...] = ()
    whole: tuple[str, ...] = ()  # why the flow must be one job; empty when it can be split
    problems: tuple[Problem, ...] = ()
    apart: tuple[str, ...] = ()  # the groups of `[ci] together` that do not hold here


def parts_of(sk: Skein, flow: str | Path) -> Parts:
    """The parts of a flow, in the order of the lines of its root (D98, D109)."""
    planned = sk.plan(flow)
    # The jobs get the inputs and the secrets; this machine may have neither.
    absent = (MISSING_INPUT, MISSING_VARIABLE)
    wrong = tuple(p for p in planned.problems if p.code not in absent)
    built = planned.plan
    if built is None or wrong:
        return Parts(problems=wrong or tuple(planned.problems))
    graph = build_graph(built.feature, built.lines)
    stops = job_lines(built)
    background = built.feature.background
    whole = tuple(
        f"the SERVE [{serve.name}] of line {_line(serve.location)} runs for the whole run"
        for serve in background.serves
    ) + tuple(
        f"the WATCH of line {watch.location.line} runs for the whole run"
        for watch in background.watch_lines
    )
    problems: list[Problem] = []
    if whole:
        groups = [stops] if stops else []
    else:
        groups, problems = _joined(sk, built, stops), together_problems(sk, [built])
    watching = [b for b in built.lines if b.line in background.watch_lines]
    found = []
    after: int | None = None
    for position, group in enumerate(groups):
        last = group[-1]
        stop = None if position == len(groups) - 1 else last
        lines = [built.lines[n] for n in sorted(_run_in(graph, after, stop))] + watching
        after = last
        bound = built.lines[last]
        number = bound.line.location.line
        everything = list(every_line(lines))
        found.append(
            Part(
                bound.key or f"line-{number}",
                number,
                str(number),
                "; ".join(_sentence(built.lines[n]) for n in group),
                tuple(sorted({tag for line in everything for tag in line.tags})),
                flow_secrets(sk, dataclasses.replace(built, lines=tuple(lines)), planned.remote),
                any(_outlives(line) for line in everything),
            )
        )
    held = () if whole else apart(sk, built)
    return Parts(tuple(found), whole, tuple(problems), held)


def _line(location: Location | None) -> int:
    return location.line if location is not None else 1


def _sentence(bound: BoundLine) -> str:
    return f"{bound.line.written_keyword} {bound.line.text}"


def _outlives(bound: BoundLine) -> bool:
    """A line with ONCE, or one that reads `{last.…}`."""
    if bound.once is not None or bound.scenario_once is not None or bound.line.sublines.once:
        return True
    text = json.dumps(to_json(bound), ensure_ascii=False)
    return bound.step_id == RECORD_ONCE_ID or '"namespace": "last"' in text or "{last." in text


def _run_in(graph: Graph, after: int | None, stop: int | None) -> set[int]:
    """The lines that can run in a job that goes on after the stop line `after` and pauses
    after `stop`, or goes to the end."""
    if after is None:
        queue = [graph.entry] if graph.entry is not None else []
    else:
        queue = [e.target for e in graph.out_edges(after) if e.kind not in (CALL, RETURN)]
    seen: set[int] = set()
    while queue:
        node = queue.pop()
        if node in seen:
            continue
        seen.add(node)
        queue += [
            edge.target
            for edge in graph.out_edges(node)
            if edge.kind != RETURN and (node != stop or edge.kind == CALL)
        ]
    return seen


def _joined(sk: Skein, built: Plan, stops: list[int]) -> list[list[int]]:
    """The stop lines in groups: those that `[ci] together` joins, and each other one alone."""
    groups = [[node] for node in stops]
    for wanted in sk.config.together:
        found = places(built, wanted)
        if found and neighbours(found):
            first = next(g for g in groups if stops[found[0]] in g)
            for node in [stops[position] for position in found]:
                other = next(g for g in groups if node in g)
                if other is not first:
                    first += other
                    groups.remove(other)
    return groups
