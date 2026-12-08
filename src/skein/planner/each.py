"""The sub-lines of an `Each` line against its source (docs/19); `slice`/`chunk` parameters.

A source is a list, a `Rows` value or a file. Its type comes from the producer's output
type. When it is not known (a `json` or `Run` value, an input or config value, a loop
variable), the scenario kind checks it at run time instead.
"""

from __future__ import annotations

from skein.model.binding import Reference
from skein.model.feature import Each
from skein.model.plan import Problem
from skein.planner.dataflow import EACH_OUTPUTS, WRONG_TYPE, PlanInfo, _producers, _text
from skein.planner.graph import Graph
from skein.sdk.values import source_problem

KINDS = ("list", "rows", "file")
HINTS = {
    "list": "Remove the sub-line: an Each over a list passes one item at a time.",
    "rows": "Write 'In batches of <n>' under the Each line, for example 'In batches of 500'.",
    "file": "Write 'In chunks of <size>' under the Each line, for example 'In chunks of 64 MB'.",
}
ELEMENT = {"slice": "rows", "chunk": "file"}  # the source kind whose passes a type takes
NAMES = {"rows": "Rows", "file": "File"}


def check_each(graph: Graph, plan: PlanInfo) -> list[Problem]:
    producers = _producers(graph)
    sources: dict[str, set[str | None]] = {}  # loop variable -> kinds of its sources
    problems: list[Problem] = []
    for bound in graph.lines:
        control = bound.line.control
        if not isinstance(control, Each):
            continue
        kind = source_type(graph, plan, producers, control.source)
        sources.setdefault(control.var, set()).add(kind)
        if kind not in KINDS:
            continue  # not known at plan time, or a wrong type the data-flow check reports
        sublines = bound.line.sublines
        found = source_problem(kind, sublines.batch, sublines.chunk)
        if found is not None:
            problems.append(Problem(found[0], found[1], bound.line.location, HINTS[kind]))
    for bound in graph.lines:
        step = plan.steps.get(bound.step_id or "")
        for param in step.params if step else ():
            binding = bound.params.get(param.name)
            # Other references are type-checked with data flow (D004, D009).
            if param.type not in ELEMENT or not isinstance(binding, Reference):
                continue
            if binding.namespace != "each":
                continue
            need, kinds = ELEMENT[param.type], sources.get(binding.path[0], set())
            if len(binding.path) == 1 and (not kinds or None in kinds or need in kinds):
                continue  # fits, or not known until run time, or not a loop variable (D006)
            problems.append(
                Problem(
                    WRONG_TYPE,
                    f"{_text(binding)} is not a {param.type}, but {param.name} takes one",
                    bound.line.location,
                    f"Use the variable of an Each over {NAMES[need]}: {{each.<x>}}.",
                )
            )
    return problems


def source_type(
    graph: Graph, plan: PlanInfo, producers: dict[str, int], reference: Reference
) -> str | None:
    """`list`, `rows`, `file`, another type name, or None when not known at plan time. Only
    an output has a type; an input or config value is a value, checked at run time."""
    if reference.namespace != "ref" or len(reference.path) != 2:
        return None
    node = producers.get(reference.path[0])
    if node is None:
        return None
    bound = graph.lines[node]
    if isinstance(bound.line.control, Each):
        outputs = dict(EACH_OUTPUTS)
    else:
        step = plan.steps.get(bound.step_id or "")
        outputs = dict(step.outputs) if step else {}
    output = outputs.get(reference.path[1])
    if output is None or output == "any":
        return None
    base = output.split("[", 1)[0]
    return {"list": "list", "Rows": "rows", "File": "file"}.get(base, output)
