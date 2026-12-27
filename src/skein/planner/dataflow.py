"""Check that every reference is produced on every path."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from skein.model.binding import Binding, Reference, Table, Template
from skein.model.definitions import ParamDef, StepDef
from skein.model.feature import Feature, Location, Return, Run
from skein.model.plan import BoundLine, Problem, every_line
from skein.planner.graph import CALL, FAIL, HANDLER, RETURN, Graph
from skein.sdk.patterns import accepts, convert_literal
from skein.sdk.step import File
from skein.sdk.values import Folder, Rows, is_secret, is_value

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
PARALLEL_OUTPUT = "P040"

# The outputs of a `RUN` line that runs an outline (docs/20 · Outputs).
OUTLINE_OUTPUTS = {"results": "list", "failed": "int", "rejected": "File", "rows": "Rows"}
# One more when the outline ends with OTHERWISE: how many of its passes that settled.
SETTLED = "settled"
# The source of an outline: a list, or (docs/19) a Rows output, a File or a path as text. Its
# sub-lines are checked against its type in planner/outline.py.
PER_SOURCE = ParamDef("the PER source", "list")
LAST_FACTS = ("started", "finished", "run")
RUN_FACTS: dict[str, tuple[str, ...]] = {"id": (), "failure": ("step", "reason", "message")}
PYTHON_TYPES: dict[str, type] = {
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "list": list,
    "dict": dict,
    "File": File,
    "Folder": Folder,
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
    # Problems found while resolving references (planner/scopes.py), kept for the tests.
    resolution: tuple[Problem, ...] = ()


def definitely_produced(graph: Graph, node: int) -> set[str]:
    """Reference names committed on every path from the entry to this line."""
    return set(_states(graph)[node][0])


def possibly_produced(graph: Graph, node: int) -> set[str]:
    """Reference names committed on at least one path from the entry to this line."""
    return set(_states(graph)[node][1])


def check_references(graph: Graph, plan: PlanInfo) -> list[Problem]:
    """The Data flow row of the plan checks, with the `?` rule and the output checks."""
    producers = _producers(graph)
    problems: list[Problem] = []
    for node, bound in enumerate(graph.lines):
        definite, possible = _states(graph)[node]
        in_handler = graph.handler is not None and graph.scenario_of[node] == graph.handler
        for item in every_line((bound,)):  # an OTHERWISE reads what its line can read
            if item is bound.scenario_otherwise:
                definite, possible = after_failure(graph, graph.scenario_of[node])
            for reference, param in _references(item, plan):
                problems.extend(
                    _check(
                        graph,
                        plan,
                        item.line.location,
                        reference,
                        param,
                        producers=producers,
                        definite=definite,
                        possible=possible,
                        in_handler=in_handler,
                    )
                )
        definite, possible = _states(graph)[node]
        # The values of ONCE are read before the line.
        others = {**bound.given, "": bound.once, "title": bound.scenario_once}
        for key, binding in others.items():
            if not isinstance(binding, Reference):
                continue
            before = definite, possible
            number, route, _ = key.partition(":")
            if route and bound.line.sublines.routes[int(number)].condition.kind != "failed":
                # The GO of a route reads after its line has ended; a failed line gives nothing.
                more, maybe = produced_by(graph, node)
                before = definite | more, possible | maybe
            at = title_once(graph, plan.feature, node) if key == "title" else None
            problems.extend(
                _check(
                    graph,
                    plan,
                    at or bound.line.location,
                    binding,
                    None,
                    producers=producers,
                    definite=before[0],
                    possible=before[1],
                    in_handler=in_handler,
                )
            )
    return problems


def check_handler(graph: Graph, plan: PlanInfo, given: Mapping[str, Binding]) -> list[Problem]:
    """What the global handler gives to a scenario with `NEEDS`: it reads as the lines of the
    handler do."""
    at = plan.feature.background.location or plan.feature.location
    nothing = frozenset[str]()
    problems: list[Problem] = []
    for binding in given.values():
        if isinstance(binding, Reference):
            problems += _check(
                graph,
                plan,
                at,
                binding,
                None,
                producers=_producers(graph),
                definite=nothing,
                possible=nothing,
                in_handler=True,
            )
    return problems


def _commits(line: BoundLine) -> bool:
    """A step line commits its outputs; a `RUN` line commits `value` when its scenario
    returns one, or the outputs of an outline."""
    return line.line.control is None or isinstance(line.line.control, Run)


def _producers(graph: Graph) -> dict[str, int]:
    if "producers" not in graph.cache:
        found: dict[str, int] = {}
        for node, line in enumerate(graph.lines):
            if line.key and _commits(line):
                found.setdefault(line.key, node)
        graph.cache["producers"] = found
    producers: dict[str, int] = graph.cache["producers"]
    return producers


def _produces(graph: Graph, node: int, summarise: Summarise) -> State:
    line = graph.lines[node]
    control = line.line.control
    if graph.is_parallel(node):
        # Its outputs come later, for the scenarios that name it in AFTER; see `_called`.
        mark = frozenset({_mark(node)})
        return mark, mark
    if isinstance(control, Run) and control.target in graph.outlines:
        # A pass runs on a branch of the context: only the line's own outputs are committed.
        name = frozenset({line.key}) if line.key else frozenset()
        return name, name
    if isinstance(control, Run):  # a call shares the context: its commits stay
        definite, possible = summarise(control.target)
        if line.otherwise is not None:  # those of a call that failed do not
            definite = frozenset()
        if line.key:
            returns = [
                isinstance(graph.lines[exit].line.control, Return)
                for exit in graph.frame_exits(control.target)
            ]
            name = frozenset({line.key})
            if returns and all(returns):
                definite |= name
            if any(returns):
                possible |= name
        return definite, possible
    if _commits(line) and line.key:
        name = frozenset({line.key})
        return name, name
    return frozenset(), frozenset()


def _mark(node: int) -> str:
    """The name under which the states below know that this parallel RUN line has run."""
    return f"&{node}"


def _names(names: frozenset[str]) -> frozenset[str]:
    return frozenset(name for name in names if not name.startswith("&"))


def _called(graph: Graph, node: int, state: State) -> State:
    """The state in which a scenario starts that this RUN line calls: with the outputs of the
    runs its AFTER names. Runs belong to the scenario that started them, so the called one
    cannot name them."""
    definite, possible = state
    target = getattr(graph.lines[node].line.control, "target", "")
    added: tuple[set[str], set[str]] = (set(), set())
    for name in graph.after.get(target, ()):
        for run in graph.runs_before(node, name):
            key = graph.lines[run].key
            if key and _mark(run) in definite:
                added[0].add(key)
            if key and _mark(run) in possible:
                added[1].add(key)
    return _names(definite) | added[0], _names(possible) | added[1]


def _states(graph: Graph) -> dict[int, State]:
    if "states" not in graph.cache:
        graph.cache["states"] = _solve(
            graph,
            frozenset(range(len(graph.lines))),
            graph.entry,
            lambda scenario: _summary(graph, scenario, ()),
        )
        graph.cache["states"] = {
            node: (_names(state[0]), _names(state[1]))
            for node, state in graph.cache["states"].items()
        }
    states: dict[int, State] = graph.cache["states"]
    return states


def states_in(graph: Graph, scenario: str) -> dict[int, State]:
    """The state at each line of the scenario; when nothing reaches it yet, as if it were
    called with nothing produced before."""
    states = _states(graph)
    start = graph.first_line.get(scenario)
    if start is None or start == graph.entry or graph.in_edges(start):
        return states
    return _solve(
        graph, graph.frame_nodes(scenario), start, lambda target: _summary(graph, target, ())
    )


def after_failure(graph: Graph, scenario: str) -> State:
    """The state in which the `OTHERWISE` of a scenario runs: any line of the call may have
    failed, so only what was there before its first line is there for certain."""
    states = states_in(graph, scenario)
    definite, possible = states[graph.first_line[scenario]]
    for node in graph.frame_nodes(scenario):
        possible |= states[node][1] | produced_by(graph, node)[1]
    return definite, _names(possible)


def produced_by(graph: Graph, node: int) -> State:
    """What the line itself commits, on every path and on some path."""
    return _produces(graph, node, lambda target: _summary(graph, target, ()))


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
    if has_otherwise(graph, scenario):
        definite = frozenset()  # its OTHERWISE can end the call after any line
    result = (definite, _names(possible))
    graph.cache[key] = result
    return result


def _solve(
    graph: Graph, nodes: frozenset[int], start: int | None, summarise: Summarise
) -> dict[int, State]:
    """Forward data flow to a fixed point: intersection for definite, union for possible."""
    universe = frozenset(_producers(graph)) | {
        _mark(node) for node in range(len(graph.lines)) if graph.is_parallel(node)
    }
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
                if edge.kind in (CALL, HANDLER):
                    source_definite, source_possible = _called(
                        graph, edge.source, (source_definite, source_possible)
                    )
                new_definite &= source_definite
                new_possible |= source_possible
            if (new_definite, new_possible) != (definite[node], possible[node]):
                definite[node], possible[node] = new_definite, new_possible
                changed = True
    return {node: (definite[node], possible[node]) for node in nodes}


def title_once(graph: Graph, feature: Feature, node: int) -> Location | None:
    """Where the `ONCE` line under the title of this line's scenario stands."""
    name = graph.scenario_of[node]
    return next((s.once.location for s in feature.scenarios if s.once and s.name == name), None)


def line_references(bound: BoundLine) -> Iterator[Reference]:
    """Every reference the line reads, from its parameters, its control line, its `ONCE` line and
    what it gives to a scenario with `NEEDS`; the first line of a scenario also reads that of
    the title."""
    yield from (reference for reference, _ in _pairs(bound, {}))
    others = (*bound.given.values(), bound.once, bound.scenario_once)
    yield from (value for value in others if isinstance(value, Reference))


def _references(bound: BoundLine, plan: PlanInfo) -> Iterator[tuple[Reference, ParamDef | None]]:
    step = plan.steps.get(bound.step_id or "")
    return _pairs(bound, {param.name: param for param in step.params} if step else {})


def _pairs(
    bound: BoundLine, params: Mapping[str, ParamDef]
) -> Iterator[tuple[Reference, ParamDef | None]]:
    for name, binding in bound.params.items():
        if isinstance(binding, Reference):
            yield (
                binding,
                PER_SOURCE if name == "source" and bound.step_id is None else params.get(name),
            )
        elif isinstance(binding, Template):
            for part in binding.parts:
                if isinstance(part, Reference):
                    yield part, None
        elif isinstance(binding, Table):
            for row in binding.rows:
                for cell in row:
                    if isinstance(cell, Reference):
                        yield cell, None
                    elif isinstance(cell, Template):
                        for part in cell.parts:
                            if isinstance(part, Reference):
                                yield part, None


def _text(reference: Reference) -> str:
    parts = (
        reference.path
        if reference.namespace in ("ref", "unresolved", "each")
        else (reference.namespace, *reference.path)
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
    in_handler: bool,
) -> list[Problem]:
    text = _text(reference)
    if reference.namespace == "each":
        return []  # resolved by planner/scopes.py, which checks that the variable is visible
    if reference.namespace == "run":
        return _run_fact(reference, text, location)
    if reference.namespace == "last":
        return _last_fact(reference, text, location)
    if reference.namespace == "failure":
        return _failure_fact(reference, text, location)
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
                "Read an output of a step or RUN line, named by AS or by the step name.",
            )
        ]
    if in_handler:
        # The handler runs after a failure, and a failed line commits nothing, so a
        # value is missing on some path by definition. The ? above says that is fine.
        return _output(graph, plan, producers[name], reference, param, location)
    if name not in possible and graph.is_parallel(producers[name]):
        run = graph.lines[producers[name]].line
        target = getattr(run.control, "target", "")
        return [
            Problem(
                PARALLEL_OUTPUT,
                f"{text} is an output of the parallel scenario {target!r} (line "
                f"{run.location.line}), which may still run here",
                location,
                f"Read it in a scenario that ends with AFTER [{target}].",
            )
        ]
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
    if param is None or value is None or is_value(value) or _fits(value, param.type):
        return []
    if is_secret(value) and param.type == "str":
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
    if is_secret(value):
        return "a secret text"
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
        return False  # made by a step or by a PER line, never given as text
    if type_name in ("file", "folder"):
        return isinstance(value, str)
    if type_name == "files":
        return isinstance(value, str) or (
            isinstance(value, list) and all(isinstance(item, str) for item in value)
        )
    return True  # str and json take anything; the engine passes other types through


def _optional(reference: Reference) -> Reference:
    return Reference(reference.namespace, reference.path, True)


def _last_fact(reference: Reference, text: str, location: Location) -> list[Problem]:
    if len(reference.path) == 1 and reference.path[0] in LAST_FACTS:
        return []
    message = f"{text} is not a fact of the last run"
    hint = "Use {last.started}, {last.finished} or {last.run}."
    return [Problem(UNKNOWN_RUN_FACT, message, location, hint)]


def _failure_fact(reference: Reference, text: str, location: Location) -> list[Problem]:
    if len(reference.path) == 1 and reference.path[0] in RUN_FACTS["failure"]:
        return []
    message = f"{text} is not a fact of the failure"
    hint = "Use {failure.step}, {failure.reason} or {failure.message}."
    return [Problem(UNKNOWN_RUN_FACT, message, location, hint)]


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


def returned_names(graph: Graph, scenario: str) -> list[frozenset[str]]:
    """The names each `RETURN` line of a call of the scenario gives; `value` without `AS`."""
    controls = (graph.lines[node].line.control for node in sorted(graph.frame_exits(scenario)))
    return [
        frozenset(name for name, _ in control.named) or frozenset({"value"})
        for control in controls
        if isinstance(control, Return)
    ]


def has_otherwise(graph: Graph, scenario: str) -> bool:
    """Whether the scenario has an `OTHERWISE` at its end."""
    first = graph.first_line.get(scenario)
    return first is not None and graph.lines[first].scenario_otherwise is not None


def run_outputs(graph: Graph, bound: BoundLine) -> dict[str, str]:
    """The outputs of a `RUN` line with their types (docs/20 · Outputs of a RUN line)."""
    control = bound.line.control
    assert isinstance(control, Run)
    if control.target in graph.outlines:
        settled = {SETTLED: "int"} if has_otherwise(graph, control.target) else {}
        return OUTLINE_OUTPUTS | settled | dict.fromkeys(bound.returns, "list")
    names = frozenset[str]().union(*returned_names(graph, control.target))
    return dict.fromkeys(sorted(names) or ("value",), "any")


def name_returns(graph: Graph) -> list[BoundLine]:
    """The lines, with the names a `RUN` line of an outline collects."""
    lines = []
    for bound in graph.lines:
        control = bound.line.control
        if isinstance(control, Run) and control.target in graph.outlines:
            names = frozenset[str]().union(*returned_names(graph, control.target)) - {"value"}
            bound = dataclasses.replace(bound, returns=tuple(sorted(names)))
        lines.append(bound)
    return lines


def _output(
    graph: Graph,
    plan: PlanInfo,
    node: int,
    reference: Reference,
    param: ParamDef | None,
    location: Location,
) -> list[Problem]:
    bound = graph.lines[node]
    if isinstance(bound.line.control, Run):
        outputs = run_outputs(graph, bound)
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
    if isinstance(bound.line.control, Run) and not reference.optional:
        exits = returned_names(graph, bound.line.control.target)
        if output in set().union(*exits) and not all(output in names for names in exits):
            return [
                Problem(
                    SOME_PATHS,
                    f"{_text(reference)}: only some RETURN lines of "
                    f"{bound.line.control.target!r} name {output!r}",
                    location,
                    f"Return it on every path, or write {_text(_optional(reference))}.",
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
    if param is PER_SOURCE and python_type in (Rows, File, str):
        return []
    return [
        Problem(
            WRONG_TYPE,
            f"{_text(reference)} is {outputs[output]}, but {param.name} takes {param.type}",
            location,
            f"Read an output of type {param.type} here.",
        )
    ]
