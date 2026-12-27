"""The plan checks that matching, binding and data flow do not cover."""

from __future__ import annotations

import difflib
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import replace
from typing import Any

from skein.builtin.pick import condition_of
from skein.builtin.start import SHORTEST_S
from skein.env.config import DriverBinding, ProjectConfig
from skein.model.binding import Binding, Literal, Reference
from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import (
    Feature,
    GoTo,
    Location,
    Requires,
    Return,
    Run,
    Scenario,
    scenarios_of,
)
from skein.model.plan import BoundLine, Problem, every_line
from skein.model.protocols import Executor, Kind, PlanView
from skein.planner.bind import scenario_ref
from skein.planner.dataflow import OUTLINE_OUTPUTS, SETTLED, has_otherwise, line_references
from skein.planner.graph import FRAME_KINDS, HANDLER, Graph
from skein.planner.scopes import root_scope
from skein.planner.withs import choose
from skein.sdk import rules as rules_module
from skein.sdk.routes import problem as route_problem
from skein.sdk.triggers import EVERY_ID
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
ONCE_WITHOUT_NAME = "P047"
TABLE_UNTAKEN = "P030"
RULE_BROKEN = "P031"

NAMESPACES = ("input", "config", "each", "run", "last")
RESERVED = NAMESPACES
KEYWORD_WORDS = frozenset(
    [
        "FLOW",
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
        "ALLOW",
        "AFTER",
        "ONCE",
        "NEEDS",
        "REQUIRES",
        "SERVE",
        "OTHERWISE",
    ]
)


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
        problems += _input_names_taken(scenario, lines, graph)
    scope_of = [graph.scenario_of[node] or root for node in range(len(lines))]
    in_root: dict[str, Location] = {}
    for node, bound in enumerate(lines):
        if bound.ref_name and scope_of[node] == root:
            in_root.setdefault(bound.ref_name, bound.line.location)
    seen: dict[str, set[str]] = {}
    for node, bound in enumerate(lines):
        if isinstance(bound.line.control, Return):
            for name, _ in bound.line.control.named:
                if is_reserved(name):
                    problems.append(_reserved(name, bound.line.location))
                elif graph.scenario_of[node] in graph.outlines and (
                    name in OUTLINE_OUTPUTS
                    or (name == SETTLED and has_otherwise(graph, graph.scenario_of[node]))
                ):
                    problems.append(
                        Problem(
                            RESERVED_NAME,
                            f"{name!r} is an output of every RUN line of an outline",
                            bound.line.location,
                            "Give the value another name.",
                        )
                    )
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


def _input_names_taken(
    scenario: Scenario, lines: Sequence[BoundLine], graph: Graph
) -> Iterator[Problem]:
    """An input of `NEEDS` with a reserved word, or with a name the scenario has already."""
    if scenario.needs is None:
        return
    at = scenario.needs.location or scenario.location
    own = {
        bound.ref_name: f"the line at {bound.line.location.line}"
        for node, bound in enumerate(lines)
        if graph.scenario_of[node] == scenario.name
    }
    if scenario.per is not None:
        own[scenario.per.var] = "the PER variable"
    for name in scenario.needs.names:
        if is_reserved(name):
            yield _reserved(name, at)
        elif name in own:
            yield Problem(
                DUPLICATE_NAME,
                f"{name} is an input of the scenario {scenario.name!r} and the name of {own[name]}",
                at,
                "Give one of them another name.",
            )


def _reserved(name: str, location: Location) -> Problem:
    return Problem(
        RESERVED_NAME,
        f"{name} is a reserved word",
        location,
        "Reserved: the keywords in any letter case, and " + ", ".join(NAMESPACES) + ".",
    )


def required_inputs(
    lines: Sequence[BoundLine],
    start: StepDef | None,
    handler: Mapping[str, Binding] | None = None,
) -> tuple[str, ...]:
    """Every `{input.x}` of the flow, then the extra parameters of the `START` step.
    `handler` is what the global handler gives."""
    names: list[str] = []
    for name in (*_input_names(lines), *_given_inputs(handler or {})):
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
    for bound in every_line(lines):
        for reference in line_references(bound):
            name = reference.path[0] if reference.path else ""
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


def check_handler_inputs(
    given: Mapping[str, Binding], inputs: Mapping[str, Any], at: Location | None
) -> list[Problem]:
    """A `{input.x}` that only the `GO` of the global handler reads, and the run was not given."""
    return [
        Problem(
            MISSING_INPUT,
            f"input {name} was not given",
            at,
            f"Run it with --input {name}=<value>.",
        )
        for name in dict.fromkeys(_given_inputs(given, required=True))
        if name not in inputs
    ]


def _given_inputs(given: Mapping[str, Binding], required: bool = False) -> Iterator[str]:
    for value in given.values():
        if not isinstance(value, Reference) or value.namespace != "input":
            continue
        if not (required and value.optional):
            yield value.path[0]


def _input_names(lines: Sequence[BoundLine]) -> Iterator[str]:
    for bound in every_line(lines):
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
    chosen, wrong = choose(bound.line, step, contracts)
    bound.line.sublines.with_drivers.update(chosen)
    safe = not wrong
    for driver, capabilities in step.drivers.items():
        name = bound.line.sublines.with_drivers.get(driver, driver)
        contract = contracts.get(name)
        if contract is None and name == driver and driver in step.optional_drivers:
            continue  # the step does without it
        bindings[driver] = name
        if contract is None:
            safe = False
            problems.append(
                Problem(
                    DRIVER_NOT_BOUND,
                    f"driver {name} is not bound in skein.toml",
                    bound.line.location,
                    f"Add a [drivers.{name}] table that names its implementation"
                    + (f", or write: WITH {step.using}." if step.using else "."),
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
    return replace(bound, drivers=bindings, safe=safe), [*problems, *wrong]


def check_environment(
    bound: BoundLine,
    step: StepDef | None,
    contracts: Mapping[str, DriverDef],
    bindings: Mapping[str, DriverBinding],
    environment: Mapping[str, str],
    defaults: Mapping[str, str] | None = None,
    has_secrets: bool = True,
) -> list[Problem]:
    """Every variable the step and its drivers declare must have a value. A secret must
    not have a default in [env]. Without `has_secrets` the jobs of the line get their secrets
    elsewhere, and their executor is asked (`skein.planner.secrets`)."""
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
        elif name not in environment and (has_secrets or name not in secrets):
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


def check_requires(model: Feature, config: ProjectConfig) -> list[Problem]:
    """A tag of a `REQUIRES` line that no executor instance offers."""
    lines = [
        *(line for scenario in scenarios_of(model) for line in scenario.lines),
        *model.background.watch_lines,
    ]
    written = [
        model.requires,
        *(scenario.requires for scenario in scenarios_of(model)),
        *(line.sublines.requires for line in lines),
    ]
    offered = _offered(config)
    problems: list[Problem] = []
    for requires in written:
        for tag in requires.tags if requires else ():
            if requires is None or tag in offered:
                continue
            close = difflib.get_close_matches(tag, sorted(offered), n=1)
            problems.append(
                Problem(
                    UNKNOWN_TAG,
                    f"no executor instance offers the tag {tag}",
                    requires.location,
                    f"Did you mean [{close[0]}]?"
                    if close
                    else "Add the tag to the `offers` of an instance in [executors].",
                )
            )
    return problems


def _offered(config: ProjectConfig) -> set[str]:
    """The tags that at least one executor instance in use offers."""
    instances = [config.executors.get(name) for name in config.executor_order]
    return {tag for instance in instances if instance for tag in instance.offers}


def place_line(
    bound: BoundLine,
    step: StepDef | None,
    inherited: Mapping[str, Requires | None],
    config: ProjectConfig,
    executors: Mapping[str, Executor],
) -> tuple[BoundLine, list[Problem]]:
    """Choose the executor instance for a line and merge the settings of its tags.
    `inherited` is what the flow and the scenario of the line require."""
    problems: list[Problem] = []
    written = {**inherited, "line": bound.line.sublines.requires}
    sources: dict[str, Sequence[str]] = {
        "project": config.default_needs if step is None or step.default_needs else (),
        "step": step.needs if step else (),
        **{origin: requires.tags for origin, requires in written.items() if requires},
    }
    origins: dict[str, tuple[str, ...]] = {}
    for origin, tags in sources.items():
        for tag in dict.fromkeys(tags):
            origins[tag] = (*origins.get(tag, ()), origin)
    effective = tuple(origins)
    bound = replace(bound, tags=effective, tag_origins=origins)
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
                settings=settings,
                not_enforced=tuple(tag for tag in effective if tag not in enforced),
            ),
            problems,
        )
    missing = sorted(set(effective) - _offered(config))
    others = [tag for tag in missing if not {"flow", "scenario", "line"} & set(origins[tag])]
    if missing and not others:
        return bound, problems  # `check_requires` reports them where they are written
    problems.append(
        Problem(
            NO_INSTANCE,
            "no executor instance offers " + ", ".join(others or sorted(effective)),
            bound.line.location,
            "Add the tags to an instance in [executors], or change what the line needs.",
        )
    )
    return bound, problems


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
    bound: BoundLine,
    step: StepDef | None,
    contracts: Mapping[str, DriverDef],
    services: Collection[str] = (),
) -> list[Problem]:
    """A dry run gives `dry_outputs` for a step it does not execute: one that declares a
    capability that is not read-only or that needs one of the `services`, which do not start,
    and every Wait step. They must cover each output."""
    if step is None or not step.outputs or step.keyword == "Watch":
        return []
    changing = step.keyword == "Wait" or any(n in services for n in bound.drivers.values())
    for driver, names in step.drivers.items():
        contract = contracts.get(bound.drivers.get(driver, driver))
        if contract is None and driver in step.optional_drivers:
            continue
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
    interval = bound.params.get("interval") if step.id == EVERY_ID else None
    if isinstance(interval, Literal) and interval.value < SHORTEST_S:
        message = "a schedule has an interval of 1 min or more"
        hint = "Schedulers count in minutes."
        problems.append(Problem(RULE_BROKEN, message, bound.line.location, hint))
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


def apply_once(bound: BoundLine) -> tuple[BoundLine, list[Problem]]:
    """A `ONCE` line with a value keeps a record, whose key has the `AS` name of the line. One
    without a value says that the line is not safe to repeat."""
    once = bound.line.sublines.once
    if once is None:
        return bound, []
    if bound.once is None:
        return replace(bound, safe=False), []
    if bound.line.sublines.as_name is not None:
        return bound, []
    return bound, [
        Problem(
            ONCE_WITHOUT_NAME,
            "a line whose ONCE has a value has no name of its own",
            once.location or bound.line.location,
            "Write AS [<name>] under the line: the name is part of what is done once.",
        )
    ]


def check_title_once(feature: Feature) -> list[Problem]:
    """`ONCE` under a title keeps a record of each call, so it needs a value."""
    return [
        Problem(
            ONCE_WITHOUT_NAME,
            f"ONCE under the title of {scenario.name!r} has no value",
            scenario.once.location or scenario.location,
            "Write what one call is for: ONCE for the order {order.id}. Without a value, ONCE "
            "stands under the lines that are not safe to repeat.",
        )
        for scenario in feature.scenarios
        if scenario.once is not None and scenario.once.reference is None
    ]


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
                message = route_problem(condition_of(route, bound), step)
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
