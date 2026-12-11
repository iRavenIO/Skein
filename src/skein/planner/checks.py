"""The plan checks that matching, binding and data flow do not cover."""

from __future__ import annotations

import difflib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from skein.env.config import DriverBinding, ProjectConfig
from skein.model.binding import Literal
from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Feature, GoTo, Location, Run, scenarios_of
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import Executor, Kind, PlanView
from skein.planner.bind import scenario_ref
from skein.planner.dataflow import line_references
from skein.planner.graph import FRAME_KINDS, HANDLER, Graph
from skein.planner.scopes import root_scope
from skein.sdk import rules as rules_module
from skein.sdk.routes import problem as route_problem
from skein.worker.values import matches_type

DUPLICATE_NAME = "P010"
RESERVED_NAME = "P011"
MISSING_INPUT = "P012"
UNCAPPED_LOOP = "P013"
RECURSIVE_CALL = "P014"
DRIVER_NOT_BOUND = "P015"
MISSING_CAPABILITY = "P016"
MISSING_VARIABLE = "P017"
NO_INSTANCE = "P018"
SETTING_CONFLICT = "P019"
UNSAFE_RETRY = "P020"
NO_DESCRIPTION = "P021"
UNKNOWN_TAG = "P022"
BAD_ROUTE = "P026"
SECRET_IN_DEFAULTS = "P027"
NO_DRY_OUTPUTS = "P028"
UNKNOWN_SCENARIO = "K004"
ENTRY_IS_OUTLINE = "K009"
TARGET_IS_OUTLINE = "K010"
UNSAFE_CACHE = "P032"
TABLE_UNTAKEN = "P030"
RULE_BROKEN = "P031"

NAMESPACES = ("input", "config", "each", "run")
RESERVED = NAMESPACES
KEYWORD_WORDS = frozenset(
    [
        "FEATURE",
        "BACKGROUND",
        "SCENARIO",
        "OUTLINE",
        "START",
        "GIVEN",
        "WHEN",
        "THEN",
        "AND",
        "BUT",
        "WAIT",
        "WATCH",
        "RUN",
        "GO",
        "RETURN",
        "FAIL",
        "AS",
        "ON",
        "RETRY",
        "TIMEOUT",
        "WITH",
        "PER",
        "IN",
        "SAMPLE",
        "STOP",
    ]
)
NEEDS = "needs:"


def is_reserved(name: str) -> bool:
    """A keyword in any letter case, or a namespace (docs/20 · Reserved words)."""
    return name.lower() in NAMESPACES or name.upper() in KEYWORD_WORDS


def check_names(feature: Feature, lines: Sequence[BoundLine], graph: Graph) -> list[Problem]:
    """Names are unique in their scope and never reserved (docs/20 · Scopes)."""
    problems: list[Problem] = []
    root = root_scope(feature)
    snakes: dict[str, Location] = {}
    for scenario in feature.scenarios:
        snake = scenario_ref(scenario.name)
        if is_reserved(scenario.name) or is_reserved(snake):
            problems.append(_reserved(scenario.name, scenario.location))
        elif snake in snakes:
            problems.append(
                Problem(
                    DUPLICATE_NAME,
                    f"two scenarios are named {snake} in snake_case",
                    scenario.location,
                    f"Rename one; the other is on line {snakes[snake].line}.",
                )
            )
        else:
            snakes[snake] = scenario.location
        if scenario.per is not None and is_reserved(scenario.per.var):
            problems.append(_reserved(scenario.per.var, scenario.per.location or scenario.location))
    scope_of = [graph.scenario_of[node] or root for node in range(len(lines))]
    in_root: dict[str, Location] = {}
    for node, bound in enumerate(lines):
        if bound.ref_name and scope_of[node] == root:
            in_root.setdefault(bound.ref_name, bound.line.location)
    seen: dict[str, set[str]] = {}
    for node, bound in enumerate(lines):
        ref, at = bound.ref_name, bound.line.location
        target = getattr(bound.line.control, "target", "")
        if not ref:
            continue
        scope = scope_of[node]
        # docs/20 · Reserved words: an AS name, a scenario name or a PER variable. The name
        # a step gets from its own name is only checked against the namespaces.
        written = bound.line.sublines.as_name is not None
        if is_reserved(ref) if written else ref in NAMESPACES:
            problems.append(_reserved(ref, at))
        elif ref in seen.setdefault(scope, set()):
            problems.append(
                Problem(
                    DUPLICATE_NAME,
                    f"two lines are named {ref}",
                    at,
                    "Give one of them another name with AS.",
                )
            )
        elif scope != root and ref in in_root:
            problems.append(
                Problem(
                    DUPLICATE_NAME,
                    f"{ref} is already the name of the line at {in_root[ref].line} "
                    "in the root scope",
                    at,
                    "Give one of the two lines another name with AS.",
                )
            )
        elif ref in snakes and scenario_ref(target) != ref:
            problems.append(
                Problem(
                    DUPLICATE_NAME,
                    f"{ref} is already the name of a scenario",
                    at,
                    "Name this line with AS.",
                )
            )
        else:
            seen[scope].add(ref)
    return problems


def _reserved(name: str, location: Location) -> Problem:
    return Problem(
        RESERVED_NAME,
        f"{name} is a reserved word",
        location,
        "Reserved: the keywords in any letter case, and " + ", ".join(NAMESPACES) + ".",
    )


def required_inputs(lines: Sequence[BoundLine], start: StepDef | None) -> tuple[str, ...]:
    """Every `{input.x}` of the feature, then the extra parameters of the `START` step."""
    names: list[str] = []
    for name in _input_names(lines):
        if name not in names:
            names.append(name)
    for name in start.extra_params if start else ():
        if name not in names:
            names.append(name)
    return tuple(names)


def check_inputs(lines: Sequence[BoundLine], inputs: Mapping[str, Any]) -> list[Problem]:
    """A `{input.x}` that the run was not given. Extra parameters have defaults."""
    problems = []
    reported: set[str] = set()
    for bound in lines:
        for reference in line_references(bound):
            name = reference.path[0]
            missing = reference.namespace == "input" and name not in inputs
            if missing and not reference.optional and name not in reported:
                reported.add(name)
                problems.append(
                    Problem(
                        MISSING_INPUT,
                        f"input {name} was not given",
                        bound.line.location,
                        f"Run it with --input {name}=<value>.",
                    )
                )
    return problems


def _input_names(lines: Sequence[BoundLine]) -> Iterator[str]:
    for bound in lines:
        for reference in line_references(bound):
            if reference.namespace == "input":
                yield reference.path[0]


def check_loops(graph: Graph) -> list[Problem]:
    """A jump back must be a route with a cap."""
    problems = []
    for node, bound in enumerate(graph.lines):
        line = bound.line
        for route in line.sublines.routes:
            target = graph.first_line.get(route.target)
            if (
                route.condition.kind != "failed"
                and route.cap is None
                and target is not None
                and _reaches(graph, target, node)
            ):
                problems.append(
                    Problem(
                        UNCAPPED_LOOP,
                        f"the route to {route.target!r} can come back to this line",
                        route.location,
                        "End the GO line under the route with AT MOST N TIMES.",
                    )
                )
        control = line.control
        if isinstance(control, GoTo) and control.cap is None:
            target = graph.first_line.get(control.target)
            if target is not None and _reaches(graph, target, node):
                problems.append(
                    Problem(
                        UNCAPPED_LOOP,
                        f"GO to [{control.target}] can come back to this line",
                        line.location,
                        f"A jump back needs a cap: GO back to [{control.target}] AT MOST N TIMES.",
                    )
                )
    return problems


def _reaches(graph: Graph, start: int, goal: int) -> bool:
    key = f"reaches:{start}"
    if key not in graph.cache:
        seen: set[int] = set()
        queue = [start]
        while queue:
            node = queue.pop()
            if node in seen:
                continue
            seen.add(node)
            queue.extend(
                e.target
                for e in graph.out_edges(node)
                if (e.kind in FRAME_KINDS or e.kind == HANDLER) and not e.capped
            )
        graph.cache[key] = frozenset(seen)
    reachable: frozenset[int] = graph.cache[key]
    return goal in reachable


def check_calls(graph: Graph, feature: Feature) -> list[Problem]:
    """A scenario may not reach itself through `RUN`, jumps included."""
    calls: dict[str, list[tuple[str, Location]]] = {}
    for scenario in scenarios_of(feature):
        for node in sorted(graph.frame_nodes(scenario.name)):
            control = graph.lines[node].line.control
            if isinstance(control, Run):
                calls.setdefault(scenario.name, []).append(
                    (control.target, graph.lines[node].line.location)
                )
    problems: list[Problem] = []
    state: dict[str, int] = {}

    def visit(name: str, path: list[str]) -> None:
        state[name] = 1
        for target, location in calls.get(name, []):
            if state.get(target) == 1:
                cycle = [*path[path.index(target) :], target] if target in path else [*path, target]
                problems.append(
                    Problem(
                        RECURSIVE_CALL,
                        f"{target!r} can call itself: {' calls '.join(cycle)}",
                        location,
                        "Repeat with a capped route instead of a call.",
                    )
                )
            elif not state.get(target):
                visit(target, [*path, target])
        state[name] = 2

    for scenario in scenarios_of(feature):
        if not state.get(scenario.name):
            visit(scenario.name, [scenario.name])
    return problems


def resolve_drivers(
    bound: BoundLine, step: StepDef | None, contracts: Mapping[str, DriverDef]
) -> tuple[BoundLine, list[Problem]]:
    """Bind each driver the step declares and decide whether the line is safe."""
    if step is None:
        return bound, []
    problems: list[Problem] = []
    bindings: dict[str, str] = {}
    safe = True
    for driver, capabilities in step.drivers.items():
        name = bound.line.sublines.with_drivers.get(driver, driver)
        bindings[driver] = name
        contract = contracts.get(name)
        if contract is None:
            safe = False
            problems.append(
                Problem(
                    DRIVER_NOT_BOUND,
                    f"driver {name} is not bound in skein.toml",
                    bound.line.location,
                    f"Add a [drivers.{name}] table that names its implementation.",
                )
            )
            continue
        for capability in capabilities:
            declared = contract.capability(capability)
            if declared is None:
                safe = False
                problems.append(
                    Problem(
                        MISSING_CAPABILITY,
                        f"{contract.name} has no capability {capability}",
                        bound.line.location,
                        "Bind a driver whose contract has it, or change the step.",
                    )
                )
            elif not declared.safe:
                safe = False
    for driver in bound.line.sublines.with_drivers:
        if driver not in step.drivers:
            problems.append(
                Problem(
                    DRIVER_NOT_BOUND,
                    f"this step does not use a driver called {driver}",
                    bound.line.location,
                    "Drivers of this step: " + (", ".join(sorted(step.drivers)) or "none"),
                )
            )
    return replace(bound, drivers=bindings, safe=safe), problems


def check_environment(
    bound: BoundLine,
    step: StepDef | None,
    contracts: Mapping[str, DriverDef],
    bindings: Mapping[str, DriverBinding],
    environment: Mapping[str, str],
    defaults: Mapping[str, str] | None = None,
) -> list[Problem]:
    """Every variable the step and its drivers declare must have a value. A secret must
    not have a default in [env]."""
    wanted: list[str] = [_variable(name) for name in (step.env if step else ())]
    secrets = {_variable(name) for name in (step.env if step else ()) if _is_secret(name)}
    for binding_name in bound.drivers.values():
        contract = contracts.get(binding_name)
        binding = bindings.get(binding_name)
        for declared in contract.env if contract else ():
            name = _variable(declared)
            mapped = binding.env_map.get(name, name) if binding else name
            wanted.append(mapped)
            if _is_secret(declared):
                secrets.add(mapped)
    problems = []
    for name in dict.fromkeys(wanted):
        if name in secrets and name in (defaults or {}):
            problems.append(
                Problem(
                    SECRET_IN_DEFAULTS,
                    f"secret {name} has a default in [env] of skein.toml",
                    bound.line.location,
                    f"Remove {name} from [env]; export it or put it in the file given with --env.",
                )
            )
        elif name not in environment:
            problems.append(
                Problem(
                    MISSING_VARIABLE,
                    f"environment variable {name} is not set",
                    bound.line.location,
                    f"Export {name}, put it in the file given with --env, or set it in [env].",
                )
            )
    return problems


def _is_secret(declared: str) -> bool:
    return declared.endswith(":secret")


def _variable(declared: str) -> str:
    return declared.split(":", 1)[0]


def place_line(
    bound: BoundLine,
    step: StepDef | None,
    inherited: tuple[str, ...],
    config: ProjectConfig,
    executors: Mapping[str, Executor],
) -> tuple[BoundLine, list[Problem]]:
    """Choose the executor instance for a line and merge the settings of its tags."""
    problems: list[Problem] = []
    tags: list[str] = []
    if step is None or step.default_needs:
        tags.extend(config.default_needs)
    tags.extend(step.needs if step else ())
    for tag in (*inherited, *bound.line.tags):
        if tag.startswith(NEEDS) and len(tag) > len(NEEDS):
            tags.append(tag[len(NEEDS) :])
        else:
            problems.append(
                Problem(
                    UNKNOWN_TAG,
                    f"@{tag} is not a tag Skein knows",
                    bound.line.location,
                    "Write what a line needs as @needs:<tag>.",
                )
            )
    effective = tuple(dict.fromkeys(tags))
    for name in config.executor_order:
        instance = config.executors.get(name)
        if instance is None or not set(effective) <= set(instance.offers):
            continue
        settings: dict[str, Any] = dict(instance.options)
        source: dict[str, str] = {}
        for tag in effective:
            for key, value in instance.tag_settings.get(tag, {}).items():
                if key in source and settings[key] != value:
                    problems.append(
                        Problem(
                            SETTING_CONFLICT,
                            f"tags {source[key]} and {tag} set {key} differently",
                            bound.line.location,
                            f"Give {key} the same value for both tags on {name}.",
                        )
                    )
                source[key] = tag
                settings[key] = value
        enforced = frozenset(getattr(executors.get(name), "enforces", ()))
        return (
            replace(
                bound,
                executor=name,
                tags=effective,
                settings=settings,
                not_enforced=tuple(tag for tag in effective if tag not in enforced),
            ),
            problems,
        )
    offered: set[str] = set()
    for name in config.executor_order:
        instance = config.executors.get(name)
        if instance is not None:
            offered.update(instance.offers)
    missing = sorted(set(effective) - offered)
    problems.append(
        Problem(
            NO_INSTANCE,
            "no executor instance offers " + ", ".join(missing or sorted(effective)),
            bound.line.location,
            "Add the tags to an instance in [executors], or change what the line needs.",
        )
    )
    return replace(bound, tags=effective), problems


def check_retry(bound: BoundLine, step: StepDef | None) -> list[Problem]:
    """A step that is not safe is retried only when it says so itself."""
    policy = step.retry if step else None
    if bound.safe or (policy is not None and policy.unsafe_ok):
        return []
    asked = bound.line.sublines.retry is not None or (policy is not None and policy.attempts > 1)
    if not asked:
        return []
    return [
        Problem(
            UNSAFE_RETRY,
            "this step is not safe to repeat, so it cannot be retried",
            bound.line.location,
            "Remove the retry, make every capability idempotent, "
            "or set Retry(unsafe_ok=True) on the step.",
        )
    ]


def check_dry_run(
    bound: BoundLine, step: StepDef | None, contracts: Mapping[str, DriverDef]
) -> list[Problem]:
    """A dry run gives `dry_outputs` for a step it does not execute: one that declares a
    capability that is not read-only, and every Wait step. They must cover each output."""
    if step is None or not step.outputs or step.keyword == "Watch":
        return []
    changing = step.keyword == "Wait"
    for driver, names in step.drivers.items():
        contract = contracts.get(bound.drivers.get(driver, driver))
        for name in names:
            capability = contract.capability(name) if contract else None
            if capability is None or not capability.read_only:
                changing = True
    if not changing:
        return []
    given = step.dry_outputs
    if given is None:
        message = f"{step.name} has outputs but no dry_outputs, so it cannot be dry-run"
    else:
        wrong = [
            name
            for name, annotation in step.outputs.items()
            if name not in given or not matches_type(given[name], annotation)
        ]
        if not wrong:
            return []
        message = (
            f"dry_outputs of {step.name} do not give {', '.join(wrong)} with the declared type"
        )
    return [
        Problem(
            NO_DRY_OUTPUTS,
            message,
            bound.line.location,
            "Declare dry_outputs with a value of the right type for every output.",
        )
    ]


def check_literal_rules(bound: BoundLine, step: StepDef | None) -> list[Problem]:
    """A literal parameter that breaks the step's rules (`P031`)."""
    if step is None:
        return []
    problems = []
    for name, text in step.rules.items():
        binding = bound.params.get(name)
        if not isinstance(binding, Literal):
            continue
        _, broken = rules_module.check(binding.value, rules_module.parse(text))
        if broken:
            problems.append(
                Problem(
                    RULE_BROKEN,
                    f"parameter {name} breaks its rules ({text}): {', '.join(broken)}",
                    bound.line.location,
                    "Change the value, or give a reference: its rules are checked at run time.",
                )
            )
    return problems


def check_cache(bound: BoundLine, step: StepDef | None) -> list[Problem]:
    """`cache=True` on a line that is not safe (`P032`)."""
    if step is None or not step.cache or bound.safe:
        return []
    return [
        Problem(
            UNSAFE_CACHE,
            f"step {step.name} asks for the result cache, but this line is not safe to repeat",
            bound.line.location,
            "Cache only steps whose drivers are read-only or idempotent.",
        )
    ]


def check_tables(bound: BoundLine, step: StepDef | None) -> list[Problem]:
    """A data table under a step that takes none (`P030`)."""
    if step is None or "table" not in bound.params or step.table:
        return []
    return [
        Problem(
            TABLE_UNTAKEN,
            f"step {step.name} takes no table",
            bound.line.location,
            "Give the step a parameter named table, or remove the table.",
        )
    ]


def check_description(bound: BoundLine, step: StepDef | None) -> list[Problem]:
    """Every step says what it does, for people and for the catalog."""
    if step is None or step.description.strip():
        return []
    return [
        Problem(
            NO_DESCRIPTION,
            f"step {step.name} has no description",
            bound.line.location,
            "Add a doc string to the step, or set description=.",
        )
    ]


def check_kinds(
    lines: Sequence[BoundLine],
    steps: Mapping[str, StepDef],
    kinds: Mapping[str, Kind],
    view: PlanView,
) -> list[Problem]:
    """Each kind checks its own lines."""
    problems: list[Problem] = []
    for bound in lines:
        kind = kinds.get(bound.line.kind)
        if kind is not None:
            problems.extend(kind.check(bound.line, steps.get(bound.step_id or ""), view))
    return problems


def check_routes(lines: Sequence[BoundLine], steps: Mapping[str, StepDef]) -> list[Problem]:
    """A route tests a code or an output its own step declares."""
    problems = []
    for bound in lines:
        step = steps.get(bound.step_id or "")
        for route in bound.line.sublines.routes:
            if bound.line.control is not None and route.condition.kind != "failed":
                message: str | None = "a route belongs under a step line"
            elif bound.line.control is not None:
                continue  # ON [failed] under a RUN line: the local handler
            elif step is None:
                continue
            else:
                message = route_problem(route.condition, step)
            if message is not None:
                problems.append(
                    Problem(
                        BAD_ROUTE,
                        message,
                        route.location,
                        "Route on 0, a declared code, or a declared output of this step.",
                    )
                )
    return problems


def check_targets(feature: Feature) -> list[Problem]:
    """`RUN`, `GO`, a route and the handler name an existing scenario (K004); `GO`, a route
    and a handler never name an outline (K010); the entry is not an outline (K009)."""
    names = [scenario.name for scenario in feature.scenarios]
    outlines = {scenario.name for scenario in feature.scenarios if scenario.outline}
    problems: list[Problem] = []

    def check(target: str, location: Location | None, where: str, may_run: bool = False) -> None:
        if target not in names:
            close = difflib.get_close_matches(target, names, n=1)
            hint = (
                f"Did you mean {close[0]!r}?" if close else "Use the name of an existing scenario."
            )
            problems.append(
                Problem(UNKNOWN_SCENARIO, f"unknown scenario {target!r} in {where}", location, hint)
            )
        elif target in outlines and not may_run:
            problems.append(
                Problem(
                    TARGET_IS_OUTLINE,
                    f"{target!r} is an outline, so {where} cannot go to it",
                    location,
                    "An outline runs only through RUN, once per item.",
                )
            )

    background = feature.background
    if background.handler is not None:
        check(background.handler, background.location, "the BACKGROUND handler")
    for scenario in scenarios_of(feature):
        for line in scenario.lines:
            control = line.control
            # An unknown target of RUN and GO is K004 of the scenario kind.
            if isinstance(control, GoTo) and control.target in names:
                check(control.target, line.location, "a GO line")
            for route in line.sublines.routes:
                check(route.target, route.location, "a route")
    for line in background.watch_lines:
        for route in line.sublines.routes:
            check(route.target, route.location, "a route")
    if feature.root is None and feature.scenarios and feature.scenarios[0].outline:
        first = feature.scenarios[0]
        problems.append(
            Problem(
                ENTRY_IS_OUTLINE,
                f"the run would start at the outline {first.name!r}",
                first.location,
                "Add root lines that RUN it, or put a SCENARIO before it.",
            )
        )
    return problems
