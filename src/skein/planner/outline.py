"""An outline's `PER` line against its sources (docs/20 · Outlines); `slice`/`chunk` parameters.

A source is a list, a `Rows` value or a file. Its type comes from the producer's output
type, or from the value when it is known at plan time (a literal input or config value).
When it is not known, the scenario kind checks it at run time instead.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from skein.model.binding import Reference, Table, Template
from skein.model.feature import RETURNED, Per, Run
from skein.model.plan import BoundLine, Problem, every_line
from skein.planner.dataflow import WRONG_TYPE, PlanInfo, _producers, _text, run_outputs
from skein.planner.graph import Graph
from skein.sdk.values import SOURCE_NOT_A_LIST_FILE, source_kind, source_problem

ALLOW_AND_STOP = "P036"
KINDS = ("list", "rows", "file")
HINTS = {
    "list": "Remove the sub-line: a PER over a list passes one item at a time.",
    "rows": "Write IN BATCHES OF <n> under the PER line, or nothing for one row per pass.",
    "file": "Write IN CHUNKS OF <size> under the PER line, for example IN CHUNKS OF 64 MB.",
}
ELEMENT = {"slice": "rows", "chunk": "file"}  # the source kind whose passes a type takes
NAMES = {"rows": "Rows", "file": "File"}


def outline_of(graph: Graph, plan: PlanInfo, bound: BoundLine) -> Per | None:
    """The `PER` line of the outline a `RUN` line runs, or None."""
    control = bound.line.control
    if not isinstance(control, Run):
        return None
    for scenario in plan.feature.scenarios:
        if scenario.name == control.target and scenario.outline:
            return scenario.per
    return None


def check_outlines(graph: Graph, plan: PlanInfo) -> list[Problem]:
    producers = _producers(graph)
    sources: dict[str, set[str | None]] = {}  # loop variable -> kinds of its sources
    problems: list[Problem] = []
    for scenario in plan.feature.scenarios:
        if scenario.per and scenario.per.allow is not None and scenario.per.stop_on_failure:
            problems.append(
                Problem(
                    ALLOW_AND_STOP,
                    "ALLOW … FAILURES and STOP ON FAILURE cannot both stand under one PER",
                    scenario.per.location,
                    "STOP ON FAILURE ends the outline at its first failed pass; remove one.",
                )
            )
    for bound in graph.lines:
        per = outline_of(graph, plan, bound)
        source = bound.params.get("source")
        if per is None or not isinstance(source, Reference):
            continue
        kind = source_type(graph, plan, producers, source)
        # A list file without IN CHUNKS OF is indexed: its passes are rows.
        sources.setdefault(per.var, set()).add(
            "rows" if kind == "file" and per.chunk is None else kind
        )
        if kind not in KINDS:
            continue  # not known at plan time, or a wrong type the data-flow check reports
        path = known_value(plan, source)
        found = source_problem(kind, per.batch, per.chunk, path if isinstance(path, str) else None)
        if found is not None:
            hint = HINTS["file"] if found[0] == SOURCE_NOT_A_LIST_FILE else HINTS[kind]
            problems.append(Problem(found[0], found[1], per.location or bound.line.location, hint))
    for bound in every_line(graph.lines):
        step = plan.steps.get(bound.step_id or "")
        for param in step.params if step else ():
            binding = bound.params.get(param.name)
            # Other references are type-checked with data flow (D004, D009).
            if param.type not in ELEMENT or not isinstance(binding, Reference):
                continue
            if binding.namespace != "each" or len(binding.path) != 1:
                continue
            var = binding.path[0]
            kinds = sources.get(var, set())
            need = ELEMENT[param.type]
            if not kinds or None in kinds or need in kinds:
                continue  # fits, or not known until run time
            hint = f"Use the variable of a PER over {NAMES[need]}: {{<x>}}."
            problems.append(
                Problem(
                    WRONG_TYPE,
                    f"{_text(binding)} is not a {param.type}, but {param.name} takes one",
                    bound.line.location,
                    hint,
                )
            )
    problems += _row_problems(graph, plan, sources)
    return problems


ROW_FIELD_ELSEWHERE = "D013"
FIELD_OF_A_PART = "D014"


def _contexts(bound: BoundLine) -> Iterator[tuple[Reference, str]]:
    """Every reference of a line and where it stands: a `param` (whole, or in a template;
    also a table cell or doc string), the value of a `return` or the `source` of a `PER`."""
    control = bound.step_id is None
    yield from ((value, "given") for value in bound.given.values() if isinstance(value, Reference))
    for once in (bound.once, bound.scenario_once):
        if isinstance(once, Reference):
            yield once, "param"
    for name, binding in bound.params.items():
        if isinstance(binding, Reference):
            where = "param"
            if control and (name == "value" or name.startswith(RETURNED)):
                where = "return"
            elif control and name == "source":
                where = "source"
            yield binding, where
        elif isinstance(binding, Template):
            yield from ((part, "param") for part in binding.parts if isinstance(part, Reference))
        elif isinstance(binding, Table):
            for row in binding.rows:
                for cell in row:
                    if isinstance(cell, Reference):
                        yield cell, "param"
                    elif isinstance(cell, Template):
                        yield from (
                            (part, "param") for part in cell.parts if isinstance(part, Reference)
                        )


def _row_problems(
    graph: Graph, plan: PlanInfo, sources: dict[str, set[str | None]]
) -> list[Problem]:
    """`D013`: a row field where only the worker can read it is used elsewhere; `D014`: a field
    of a `Slice` or a `Chunk` (docs/20 · Loop variables)."""
    pers: dict[str, list[Per]] = {}
    for scenario in plan.feature.scenarios:
        if scenario.per is not None:
            pers.setdefault(scenario.per.var, []).append(scenario.per)
    problems: list[Problem] = []
    for bound in every_line(graph.lines):
        for reference, where in _contexts(bound):
            if reference.namespace != "each" or reference.path[0] not in pers:
                continue
            var, field = reference.path[0], len(reference.path) >= 2
            kinds = sources.get(var, set())
            for per in pers[var]:
                sliced = per.chunk is not None or (per.batch or 1) > 1
                if field and sliced:
                    problems.append(
                        Problem(
                            FIELD_OF_A_PART,
                            f"{_text(reference)}: {var} is a "
                            f"{'Chunk' if per.chunk is not None else 'Slice'}, which has no fields",
                            bound.line.location,
                            "Pass {" + var + "} to a step that reads the rows, or use "
                            "IN BATCHES OF 1.",
                        )
                    )
                elif (
                    not sliced
                    and "rows" in kinds
                    and (field if where == "given" else where != "param")
                ):
                    problems.append(
                        Problem(
                            ROW_FIELD_ELSEWHERE,
                            f"{_text(reference)} is a row of a file: the worker of the step "
                            "reads it, so it can fill only a parameter, a doc string or a cell",
                            bound.line.location,
                            "Pass it to a step, and let that step return what is needed.",
                        )
                    )
                break
    return problems


def known_value(plan: PlanInfo, reference: Reference) -> Any:
    """The value of an input or a config value that is known at plan time, or None."""
    source: Mapping[str, Any] | None = None
    if reference.namespace == "input":
        source = plan.inputs
    elif reference.namespace == "config":
        source = plan.config
    value: Any = source
    for part in reference.path:
        if not isinstance(value, Mapping) or part not in value:
            return None
        value = value[part]
    return value


def source_type(
    graph: Graph, plan: PlanInfo, producers: dict[str, int], reference: Reference
) -> str | None:
    """`list`, `rows`, `file`, another type name, or None when not known at plan time. An
    output has a type; an input or config value is known only when it is given."""
    if reference.namespace in ("input", "config"):
        return source_kind(known_value(plan, reference))
    if reference.namespace != "ref" or len(reference.path) != 2:
        return None
    node = producers.get(reference.path[0])
    if node is None:
        return None
    bound = graph.lines[node]
    if isinstance(bound.line.control, Run):
        outputs = run_outputs(graph, bound)
    else:
        step = plan.steps.get(bound.step_id or "")
        outputs = dict(step.outputs) if step else {}
    output = outputs.get(reference.path[1])
    if output is None or output == "any":
        return None
    base = output.split("[", 1)[0]
    return {"list": "list", "Rows": "rows", "File": "file", "str": "file"}.get(base, output)
