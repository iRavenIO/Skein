"""`OTHERWISE` in the plan (docs/20 · `OTHERWISE`)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Iterator, Mapping

from skein.builtin.otherwise import DONE_AGAIN_ID
from skein.builtin.pick import condition_of
from skein.model.binding import Binding, Cell, Reference, Table, Template
from skein.model.definitions import StepDef
from skein.model.feature import RETURNED, Location, Return, Run
from skein.model.plan import UNNAMED, BoundLine, Problem, every_line
from skein.planner.dataflow import PlanInfo, _producers, _text, line_references, run_outputs
from skein.planner.graph import Graph

NO_STEP = "P002"
OTHER_OUTPUTS = "P056"
FAILURE = "failure"
ANYTHING = ("any", "object")


def fit_returns(graph: Graph, plan: PlanInfo) -> tuple[list[BoundLine], list[Problem]]:
    """The lines, with the names that the outputs of the `OTHERWISE` of a scenario have in what
    the call returns. They must fit a `RETURN` line of the call: as many values, with the same
    types (`P056`). A step without outputs returns nothing."""
    lines, problems = list(graph.lines), list[Problem]()
    for scenario, node in graph.first_line.items():
        instead = lines[node].scenario_otherwise
        step = plan.steps.get(instead.step_id or "") if instead is not None else None
        returns = [
            graph.lines[at]
            for at in sorted(graph.frame_exits(scenario))
            if isinstance(graph.lines[at].line.control, Return)
        ]
        if instead is None or step is None or not step.outputs or not returns:
            continue
        found = [_fit(step, line, graph, plan) for line in returns]
        names = next((fit for fit in found if isinstance(fit, tuple)), None)
        if names is None:
            at = returns[0].line.location.line
            problems.append(
                Problem(
                    OTHER_OUTPUTS,
                    f"the outputs of the step {step.name} do not fit the RETURN line {at}: "
                    f"{found[0]}",
                    instead.line.location,
                    "Write a step that gives what the scenario returns.",
                )
            )
            continue
        lines[node] = dataclasses.replace(
            lines[node], scenario_otherwise=dataclasses.replace(instead, returns=names)
        )
    return lines, problems


def _fit(step: StepDef, line: BoundLine, graph: Graph, plan: PlanInfo) -> tuple[str, ...] | str:
    """The names under which the outputs stand for the values of this `RETURN` line, or why
    they cannot."""
    control = line.line.control
    assert isinstance(control, Return)
    if control.named:
        wanted = {name: line.params.get(f"{RETURNED}{name}") for name, _ in control.named}
        if set(wanted) != set(step.outputs):
            return f"it gives {_listed(step.outputs)}, and the line returns {_listed(wanted)}"
        pairs = [(name, step.outputs[name], value) for name, value in wanted.items()]
    else:
        if len(step.outputs) != 1:
            return f"it gives {_listed(step.outputs)}, and the line returns one value"
        pairs = [(name, given, line.params.get("value")) for name, given in step.outputs.items()]
    for name, given, value in pairs:
        type_name = _type_of(value, graph, plan)
        if type_name is not None and not _same(given, type_name):
            return f"{name!r} is {given}, and the line returns {type_name}"
    return tuple(name for name, _ in control.named) or (UNNAMED,)


def _listed(names: Iterable[str]) -> str:
    return " and ".join(names)


def _type_of(value: Binding | None, graph: Graph, plan: PlanInfo) -> str | None:
    """The type of an output that is returned, or None when it is not known before the run."""
    if not isinstance(value, Reference) or value.namespace != "ref" or len(value.path) != 2:
        return None
    node = _producers(graph).get(value.path[0])
    if node is None:
        return None
    outputs = _outputs(graph, plan, graph.lines[node])
    return outputs.get(value.path[1]) if outputs is not None else None


def _outputs(graph: Graph, plan: PlanInfo, bound: BoundLine) -> dict[str, str] | None:
    """The outputs of a step line or of a `RUN` line."""
    if isinstance(bound.line.control, Run):
        return run_outputs(graph, bound)
    step = plan.steps.get(bound.step_id or "")
    return dict(step.outputs) if step is not None else None


def with_facts(bound: BoundLine) -> BoundLine:
    """The line `OTHERWISE` with `{failure.x}` read as a fact of the failure of its line. A line
    that is named `failure` is not read here."""
    return dataclasses.replace(
        bound, params={name: _fact(value) for name, value in bound.params.items()}
    )


def _fact(binding: Binding) -> Binding:
    if isinstance(binding, Table):
        rows = tuple(tuple(_cell(cell) for cell in row) for row in binding.rows)
        return Table(binding.header, rows)
    return _cell(binding)


def _cell(cell: Cell) -> Cell:
    if isinstance(cell, Reference):
        return _reference(cell)
    if isinstance(cell, Template):
        return Template(tuple(_reference(p) if isinstance(p, Reference) else p for p in cell.parts))
    return cell


def _reference(reference: Reference) -> Reference:
    if reference.namespace != "ref" or reference.path[0] != FAILURE:
        return reference
    return Reference(FAILURE, reference.path[1:], reference.optional)


@dataclasses.dataclass(frozen=True)
class _Read:
    output: str
    text: str
    at: Location
    optional: bool = False


def check_outputs(graph: Graph, plan: PlanInfo, handler: Mapping[str, Binding]) -> list[Problem]:
    """What is read of a line must be there after its `OTHERWISE` too, with the same type
    (`P056`). `handler` is what the global handler gives."""
    problems: list[Problem] = []
    reads: dict[str, list[_Read]] | None = None
    pairs = [(bound, bound.otherwise) for bound in graph.lines]
    pairs += [(bound, _silent(graph, plan, bound)) for bound in graph.lines]
    for bound, instead in pairs:
        outputs = _outputs(graph, plan, bound)
        other = plan.steps.get(instead.step_id or "") if instead is not None else None
        if instead is None or outputs is None or other is None or other.id == DONE_AGAIN_ID:
            continue  # the last one never passes
        if reads is None:
            reads = _reads(graph, plan, handler)
        seen: set[str] = set()
        for read in [*_conditions(bound), *reads.get(bound.key or "", ())]:
            wrong = _wrong(outputs, other, read)
            if wrong is not None and read.output not in seen:
                seen.add(read.output)
                wanted = outputs[read.output]
                problems.append(
                    Problem(
                        OTHER_OUTPUTS,
                        f"{wrong}, and line {read.at.line} reads it: {read.text}",
                        instead.line.location,
                        f"Write a step that gives {read.output!r} as {wanted}.",
                    )
                )
    return problems


def check_again(graph: Graph) -> list[Problem]:
    """`the line is done again` is about the record of a line with `ONCE`, and has no meaning
    anywhere else."""
    found: list[BoundLine] = []
    for bound in graph.lines:
        if bound.once is None and bound.otherwise is not None:
            found.append(bound.otherwise)
        if bound.scenario_otherwise is not None:
            found.append(bound.scenario_otherwise)
    return [
        Problem(
            NO_STEP,
            "`the line is done again` stands only under a line with ONCE and a value",
            instead.line.location,
            "Without ONCE a later run does the line again anyway.",
        )
        for instead in found
        if instead.step_id == DONE_AGAIN_ID
    ]


def _silent(graph: Graph, plan: PlanInfo, bound: BoundLine) -> BoundLine | None:
    """The `OTHERWISE` of the scenario that a `RUN` line calls once, when its step has no
    outputs: the call then returns nothing. A pass of an outline may do so."""
    target = getattr(bound.line.control, "target", "")
    if not isinstance(bound.line.control, Run) or target in graph.outlines:
        return None
    first = graph.first_line.get(target)
    instead = graph.lines[first].scenario_otherwise if first is not None else None
    step = plan.steps.get(instead.step_id or "") if instead is not None else None
    return instead if step is not None and not step.outputs else None


def _same(given: str, wanted: str) -> bool:
    """Whether a reader of the wanted type can read the given one."""
    return given == wanted or wanted in ANYTHING or given.split("[", 1)[0] == wanted


def _wrong(outputs: Mapping[str, str], other: StepDef, read: _Read) -> str | None:
    wanted = outputs.get(read.output)
    if wanted is None:
        return None  # a problem of the reader: D003
    given = other.outputs.get(read.output)
    if given is None:
        if read.optional:
            return None
        has = f"no output {read.output!r}" if other.outputs else "no outputs"
        missing = "" if other.outputs else f"; {read.output!r} is missing"
        return f"the step {other.name} has {has}{missing}"
    if _same(given, wanted):
        return None
    return f"{read.output!r} of the step {other.name} is {given}, but the line gives {wanted}"


def _reads(graph: Graph, plan: PlanInfo, handler: Mapping[str, Binding]) -> dict[str, list[_Read]]:
    """Every read of an output, by the key of its line."""
    found: dict[str, list[_Read]] = {}
    background = plan.feature.background.location or plan.feature.location
    given = (value for value in handler.values() if isinstance(value, Reference))
    for reference, at in [*_line_reads(graph), *((value, background) for value in given)]:
        if reference.namespace == "ref" and len(reference.path) > 1:
            key, output, *_ = reference.path
            read = _Read(output, _text(reference), at, reference.optional)
            found.setdefault(key, []).append(read)
    return found


def _line_reads(graph: Graph) -> Iterator[tuple[Reference, Location]]:
    for bound in every_line(graph.lines):
        for reference in line_references(bound):
            yield reference, bound.line.location


def _conditions(bound: BoundLine) -> Iterator[_Read]:
    """What the `ON` lines under the line itself test."""
    for route in bound.line.sublines.routes:
        condition = condition_of(route, bound)
        if condition.kind in ("true", "false", "compare"):
            yield _Read(condition.name, f"ON [{condition.name}]", route.location)
