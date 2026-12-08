"""Check that every reference is produced on every path."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from skein.model.binding import Reference, Template
from skein.model.definitions import ParamDef, StepDef
from skein.model.feature import Each, Feature, Location, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.planner.graph import CALL, FAIL, HANDLER, RETURN, Edge, Graph
from skein.sdk.patterns import accepts, convert_literal
from skein.sdk.step import File
from skein.sdk.values import Rows

NO_PRODUCER = "D001"
SOME_PATHS = "D002"
UNKNOWN_OUTPUT = "D003"
WRONG_TYPE = "D004"
HANDLER_REFERENCE = "D005"
UNKNOWN_LOOP_VARIABLE = "D006"
UNKNOWN_RUN_FACT = "D007"
UNKNOWN_CONFIG = "D008"
WRONG_VALUE_TYPE = "D009"
BAD_NESTED_PATH = "D010"

EACH_OUTPUTS = {"results": "list", "failed": "int"}
# The source of an Each line: a list, or (docs/19) a Rows output or a File. Its sub-lines
# are checked against its type in planner/each.py.
EACH_SOURCE = ParamDef("the Each list", "list")
RUN_FACTS: dict[str, tuple[str, ...]] = {"id": (), "failure": ("step", "reason", "message")}
PYTHON_TYPES: dict[str, type] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "list": list,
    "dict": dict,
    "File": File,
    "Rows": Rows,
}
# The fields a reference may read inside a value that is not a dict: {ref.rows.count}.
VALUE_FIELDS = {"Rows": frozenset(Rows.__dataclass_fields__)}

State = tuple[frozenset[str], frozenset[str]]
Summarise = Callable[[str], State]


@dataclass(frozen=True)
class PlanInfo:
    """What the data-flow check needs next to the graph."""

    feature: Feature
    steps: Mapping[str, StepDef]  # step id -> definition
    config: Mapping[str, Any] | None = None  # the loaded [config]; None: not known
    inputs: Mapping[str, Any] | None = None  # the input values given to the run


def definitely_produced(graph: Graph, node: int) -> set[str]:
    """Reference names committed on every path from the entry to this line."""
    return set(_states(graph)[node][0])


def possibly_produced(graph: Graph, node: int) -> set[str]:
    """Reference names committed on at least one path from the entry to this line."""
    return set(_states(graph)[node][1])


def check_references(graph: Graph, plan: PlanInfo) -> list[Problem]:
    """The Data flow row of the plan checks, with the `?` rule and the output checks."""
    producers = _producers(graph)
    variables = each_variables(graph)
    problems: list[Problem] = []
    for node, bound in enumerate(graph.lines):
        definite, possible = _states(graph)[node]
        in_handler = graph.handler is not None and graph.scenario_of[node] == graph.handler
        for reference, param in _references(bound, plan):
            problems.extend(
                _check(
                    graph,
                    plan,
                    bound.line.location,
                    reference,
                    param,
                    producers=producers,
                    definite=definite,
                    possible=possible,
                    variables=variables[node],
                    in_handler=in_handler,
                )
            )
    return problems


def each_variables(graph: Graph) -> dict[int, frozenset[str]]:
    """The `each` variables that are defined on every path to each line."""
    if "each" not in graph.cache:
        universe = frozenset(
            line.line.control.var for line in graph.lines if isinstance(line.line.control, Each)
        )
        available = {node: universe for node in range(len(graph.lines))}
        if graph.entry is not None:
            available[graph.entry] = frozenset()
        changed = True
        while changed:
            changed = False
            for node in range(len(graph.lines)):
                incoming = [e for e in graph.in_edges(node) if e.kind != RETURN]
                if node == graph.entry or not incoming:
                    continue
                visible = universe
                for edge in incoming:
                    visible &= _visible(graph, edge, available)
                if visible != available[node]:
                    available[node] = visible
                    changed = True
        graph.cache["each"] = available
    variables: dict[int, frozenset[str]] = graph.cache["each"]
    return variables


def _visible(graph: Graph, edge: Edge, available: dict[int, frozenset[str]]) -> frozenset[str]:
    if edge.kind == HANDLER:  # the handler runs in a fresh frame, with no loop around it
        return frozenset()
    control = graph.lines[edge.source].line.control
    if edge.kind == CALL and isinstance(control, Each):
        return available[edge.source] | {control.var}
    return available[edge.source]


def _commits(line: BoundLine) -> bool:
    """A step line commits its outputs; an `Each` line commits results and failed; a named
    `Run` line commits `value` when its scenario returns one."""
    return line.line.control is None or isinstance(line.line.control, Each | Run)


def _producers(graph: Graph) -> dict[str, int]:
    if "producers" not in graph.cache:
        found: dict[str, int] = {}
        for node, line in enumerate(graph.lines):
            if line.ref_name and _commits(line):
                found.setdefault(line.ref_name, node)
        graph.cache["producers"] = found
    producers: dict[str, int] = graph.cache["producers"]
    return producers


def _produces(graph: Graph, node: int, summarise: Summarise) -> State:
    line = graph.lines[node]
    control = line.line.control
    if isinstance(control, Run):  # a call shares the context: its commits stay
        definite, possible = summarise(control.target)
        if line.ref_name:
            returns = [
                isinstance(graph.lines[exit].line.control, Return)
                for exit in graph.frame_exits(control.target)
            ]
            name = frozenset({line.ref_name})
            if returns and all(returns):
                definite |= name
            if any(returns):
                possible |= name
        return definite, possible
    if _commits(line) and line.ref_name:
        name = frozenset({line.ref_name})
        return name, name
    return frozenset(), frozenset()


def _states(graph: Graph) -> dict[int, State]:
    if "states" not in graph.cache:
        graph.cache["states"] = _solve(
            graph,
            frozenset(range(len(graph.lines))),
            graph.entry,
            lambda scenario: _summary(graph, scenario, ()),
        )
    states: dict[int, State] = graph.cache["states"]
    return states


def _summary(graph: Graph, scenario: str, stack: tuple[str, ...]) -> State:
    """What a frame that starts at this scenario commits, on every path and on some path."""
    key = f"summary:{scenario}"
    if key in graph.cache:
        cached: State = graph.cache[key]
        return cached
    exits = graph.frame_exits(scenario)
    if scenario in stack or not exits:  # a recursive call is a plan problem of its own
        return frozenset(), frozenset()

    def summarise(target: str) -> State:
        return _summary(graph, target, (*stack, scenario))

    states = _solve(graph, graph.frame_nodes(scenario), graph.first_line.get(scenario), summarise)
    definite = frozenset(_producers(graph))
    possible: frozenset[str] = frozenset()
    for node in exits:
        produced = _produces(graph, node, summarise)
        definite &= states[node][0] | produced[0]
        possible |= states[node][1] | produced[1]
    result = (definite, possible)
    graph.cache[key] = result
    return result


def _solve(
    graph: Graph, nodes: frozenset[int], start: int | None, summarise: Summarise
) -> dict[int, State]:
    """Forward data flow to a fixed point: intersection for definite, union for possible."""
    universe = frozenset(_producers(graph))
    definite = {node: universe for node in nodes}
    possible = {node: frozenset[str]() for node in nodes}
    if start is not None and start in nodes:
        definite[start] = frozenset()
    changed = True
    while changed:
        changed = False
        for node in sorted(nodes):
            incoming = [
                edge
                for edge in graph.in_edges(node)
                if edge.kind != RETURN and edge.source in nodes
            ]
            if node == start or not incoming:
                continue
            new_definite = universe
            new_possible: frozenset[str] = frozenset()
            for edge in incoming:
                source_definite, source_possible = definite[edge.source], possible[edge.source]
                if edge.kind not in (FAIL, HANDLER, CALL):  # a failed line commits nothing
                    produced = _produces(graph, edge.source, summarise)
                    source_definite |= produced[0]
                    source_possible |= produced[1]
                new_definite &= source_definite
                new_possible |= source_possible
            if (new_definite, new_possible) != (definite[node], possible[node]):
                definite[node], possible[node] = new_definite, new_possible
                changed = True
    return {node: (definite[node], possible[node]) for node in nodes}


def line_references(bound: BoundLine) -> Iterator[Reference]:
    """Every reference the line reads, from its parameters and its control line."""
    return (reference for reference, _ in _pairs(bound, {}))


def _references(bound: BoundLine, plan: PlanInfo) -> Iterator[tuple[Reference, ParamDef | None]]:
    step = plan.steps.get(bound.step_id or "")
    return _pairs(bound, {param.name: param for param in step.params} if step else {})


def _pairs(
    bound: BoundLine, params: Mapping[str, ParamDef]
) -> Iterator[tuple[Reference, ParamDef | None]]:
    for name, binding in bound.params.items():
        if isinstance(binding, Reference):
            yield binding, params.get(name)
        elif isinstance(binding, Template):
            for part in binding.parts:
                if isinstance(part, Reference):
                    yield part, None
    control = bound.line.control
    if isinstance(control, Each):
        yield control.source, EACH_SOURCE
    elif isinstance(control, Return):
        yield control.value, None


def _text(reference: Reference) -> str:
    parts = (
        reference.path if reference.namespace == "ref" else (reference.namespace, *reference.path)
    )
    return "{" + ".".join(parts) + ("?" if reference.optional else "") + "}"


def _check(
    graph: Graph,
    plan: PlanInfo,
    location: Location,
    reference: Reference,
    param: ParamDef | None,
    *,
    producers: dict[str, int],
    definite: frozenset[str],
    possible: frozenset[str],
    variables: frozenset[str],
    in_handler: bool,
) -> list[Problem]:
    text = _text(reference)
    if reference.namespace == "each":
        if reference.path[0] in variables:
            return []
        return [
            Problem(
                UNKNOWN_LOOP_VARIABLE,
                f"{text} is not a loop variable here",
                location,
                "Use the variable of an Each line that runs this scenario.",
            )
        ]
    if reference.namespace == "run":
        return _run_fact(reference, text, location)
    if reference.namespace == "config":
        return _config_value(plan, reference, text, param, location)
    if reference.namespace == "input":
        return _input_value(plan, reference, text, param, location)
    if reference.namespace != "ref":
        return []
    if in_handler and not reference.optional:
        return [
            Problem(
                HANDLER_REFERENCE,
                f"the global handler cannot read {text}",
                location,
                "In the handler read input, config or run, or mark the reference with ?.",
            )
        ]
    name = reference.path[0]
    if name not in producers:
        return [
            Problem(
                NO_PRODUCER,
                f"no line produces {name}",
                location,
                "Read an output of a step or Each line, named by As: or by the step name.",
            )
        ]
    if in_handler:
        # The handler runs after a failure, and a failed line commits nothing, so a
        # value is missing on some path by definition. The ? above says that is fine.
        return _output(graph, plan, producers[name], reference, param, location)
    if name not in possible:
        return [
            Problem(
                NO_PRODUCER,
                f"no path to this line produces {name}",
                location,
                f"Put the line that produces {name} before this one.",
            )
        ]
    problems = []
    if name not in definite and not reference.optional:
        problems.append(
            Problem(
                SOME_PATHS,
                f"{name} is produced on only some paths to this line",
                location,
                f"Produce it on every path, or write {_text(_optional(reference))}.",
            )
        )
    return problems + _output(graph, plan, producers[name], reference, param, location)


_MISSING = object()


def _config_value(
    plan: PlanInfo, reference: Reference, text: str, param: ParamDef | None, location: Location
) -> list[Problem]:
    """`{config.a.b}` names a key of the loaded `[config]`, of a type the parameter takes."""
    if plan.config is None:
        return []
    value: Any = plan.config
    for part in reference.path:
        value = value.get(part, _MISSING) if isinstance(value, Mapping) else _MISSING
        if value is _MISSING:
            break
    if value is _MISSING:
        if reference.optional:
            return []
        return [
            Problem(
                UNKNOWN_CONFIG,
                f"{text} is not a key of [config] in skein.toml",
                location,
                "Add the key to [config], or mark the reference with ?.",
            )
        ]
    return _value_type(value, text, param, location)


def _input_value(
    plan: PlanInfo, reference: Reference, text: str, param: ParamDef | None, location: Location
) -> list[Problem]:
    if plan.inputs is None or len(reference.path) != 1 or reference.path[0] not in plan.inputs:
        return []
    return _value_type(plan.inputs[reference.path[0]], text, param, location)


def _value_type(value: Any, text: str, param: ParamDef | None, location: Location) -> list[Problem]:
    """Whether a config or input value converts to the parameter type, as the engine does."""
    if param is None or value is None or _fits(value, param.type):
        return []
    return [
        Problem(
            WRONG_VALUE_TYPE,
            f"{text} is {_kind_of(value)}, but {param.name} takes {param.type}",
            location,
            f"Give a value that is a {param.type}.",
        )
    ]


def _kind_of(value: Any) -> str:
    if isinstance(value, dict):
        return "a table"
    return f"a {type(value).__name__} ({value!r})"


def _fits(value: Any, type_name: str) -> bool:
    if type_name in ("int", "float"):
        if isinstance(value, bool):
            return False
        try:
            convert_literal(str(value), type_name)
        except ValueError:
            return False
        return True
    if type_name == "list":
        if isinstance(value, str):
            try:
                convert_literal(value, "list")
            except ValueError:
                return False
            return True
        return isinstance(value, list)
    if type_name in ("rows", "slice", "chunk"):
        return False  # made by a step or by Each, never given as text
    if type_name == "file":
        return isinstance(value, str)
    if type_name == "files":
        return isinstance(value, str) or (
            isinstance(value, list) and all(isinstance(item, str) for item in value)
        )
    return True  # str and json take anything; the engine passes other types through


def _optional(reference: Reference) -> Reference:
    return Reference(reference.namespace, reference.path, True)


def _run_fact(reference: Reference, text: str, location: Location) -> list[Problem]:
    allowed = RUN_FACTS.get(reference.path[0])
    parts = reference.path[1:]
    if allowed is not None and (not allowed or (len(parts) == 1 and parts[0] in allowed)):
        return []
    return [
        Problem(
            UNKNOWN_RUN_FACT,
            f"{text} is not a fact of the run",
            location,
            "Use {run.id}, {run.failure.step}, {run.failure.reason} or {run.failure.message}.",
        )
    ]


def _output(
    graph: Graph,
    plan: PlanInfo,
    node: int,
    reference: Reference,
    param: ParamDef | None,
    location: Location,
) -> list[Problem]:
    bound = graph.lines[node]
    if isinstance(bound.line.control, Each):
        outputs = dict(EACH_OUTPUTS)
    elif isinstance(bound.line.control, Run):
        outputs = {"value": "any"}
    else:
        step = plan.steps.get(bound.step_id or "")
        if step is None:  # the line matched no step; that problem is reported already
            return []
        outputs = dict(step.outputs)
    output = reference.path[1]
    if output not in outputs:
        return [
            Problem(
                UNKNOWN_OUTPUT,
                f"{bound.ref_name} has no output {output!r}",
                location,
                "Outputs of that line: " + (", ".join(sorted(outputs)) or "none"),
            )
        ]
    if len(reference.path) > 2:
        # A path into a value: only a dict (or the value of a `Run`) has keys to read.
        if outputs[output].split("[", 1)[0] in ("dict", "any"):
            return []
        if len(reference.path) == 3 and reference.path[2] in VALUE_FIELDS.get(outputs[output], ()):
            return []
        return [
            Problem(
                BAD_NESTED_PATH,
                f"{_text(reference)}: {output} is {outputs[output]}, which has no keys to read",
                location,
                f"Read {{{reference.path[0]}.{output}}}, or make the output a dict.",
            )
        ]
    if param is None:
        return []
    python_type = PYTHON_TYPES.get(outputs[output].split("[", 1)[0])
    if python_type is None or accepts(param.type, python_type):
        return []
    if param is EACH_SOURCE and python_type in (Rows, File):
        return []
    return [
        Problem(
            WRONG_TYPE,
            f"{_text(reference)} is {outputs[output]}, but {param.name} takes {param.type}",
            location,
            f"Read an output of type {param.type} here.",
        )
    ]
