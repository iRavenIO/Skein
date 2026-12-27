"""Turn a flow file into a checked Plan."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from skein.env.config import ProjectConfig
from skein.language.parser import parse
from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import (
    FEATURE_SUFFIX,
    Feature,
    Line,
    Location,
    Requires,
    Run,
    scenarios_of,
)
from skein.model.plan import BoundLine, Plan, Problem, change_each, every_line, seal
from skein.model.protocols import Executor
from skein.planner import serve
from skein.planner.bind import bind_line
from skein.planner.checks import (
    apply_once,
    check_cache,
    check_calls,
    check_description,
    check_dry_run,
    check_environment,
    check_handler_inputs,
    check_inputs,
    check_kinds,
    check_literal_rules,
    check_loops,
    check_names,
    check_requires,
    check_retry,
    check_routes,
    check_tables,
    check_targets,
    check_title_once,
    place_line,
    required_inputs,
    resolve_drivers,
)
from skein.planner.dataflow import PlanInfo, check_handler, check_references, name_returns
from skein.planner.graph import build_graph
from skein.planner.inputs import check_paths
from skein.planner.match import match_line
from skein.planner.needs import bind_given, bind_handler, check_start
from skein.planner.otherwise import check_again, check_outputs, fit_returns, with_facts
from skein.planner.outline import check_outlines
from skein.planner.parallel import check_parallel
from skein.planner.scopes import assign_keys, resolve_all, resolve_handler
from skein.planner.secrets import beside_engine
from skein.planner.stops import line_hash
from skein.planner.validation import resolve_files
from skein.registry import Registry
from skein.registry.remote import Remote
from skein.registry.schemas import schema_problems
from skein.registry.secrets import check_secrets
from skein.registry.settings import resolve_log_service, resolve_tracing_service


@dataclass(frozen=True)
class _View:
    """What a kind sees of the plan while it is being checked."""

    feature: Feature
    contracts: Mapping[str, DriverDef]


def bind_lines(
    model: Feature, registry: Registry, services: Mapping[str, DriverDef] | None = None
) -> tuple[list[BoundLine], dict[str, StepDef], list[Problem]]:
    """Every line with its step and its parameters. A line with a problem is kept bare.
    `services` are the contracts of the services that a `WITH` line can name."""
    contracts = {**registry.known_contracts, **(services or {})}
    problems: list[Problem] = []
    steps: dict[str, StepDef] = {}
    bound: list[BoundLine] = []
    written = [line for scenario in scenarios_of(model) for line in scenario.lines]
    for line in [*written, *model.background.watch_lines]:
        found: StepDef | None = None
        if line.control is None:
            matched = match_line(line, registry.sources, contracts)
            if isinstance(matched, Problem):
                problems.append(matched)
                bound.append(BoundLine(line, None))
                continue
            found = matched
            steps[found.id] = found
        result = bind_line(line, found)
        if isinstance(result, list):
            problems.extend(result)
            name = line.sublines.as_name or (found.name if found else None)
            bound.append(BoundLine(line, found.id if found else None, ref_name=name))
        else:
            bound.append(result)
    for node, item in enumerate(bound):
        if item.line.sublines.otherwise is None:
            continue
        instead = _bind_otherwise(item.line.sublines.otherwise, registry, contracts, steps)
        if isinstance(instead, list):
            problems.extend(instead)
        else:
            bound[node] = dataclasses.replace(item, otherwise=instead)
    firsts = {id(s.lines[0]): s.otherwise for s in model.scenarios if s.lines}
    for node, item in enumerate(bound):
        at_end = firsts.get(id(item.line))
        if at_end is None:
            continue
        instead = _bind_otherwise(at_end, registry, contracts, steps)
        if isinstance(instead, list):
            problems.extend(instead)
        else:
            bound[node] = dataclasses.replace(item, scenario_otherwise=instead)
    bound, wrong = bind_given(model, bound)
    return bound, steps, problems + wrong


def _bind_otherwise(
    line: Line,
    registry: Registry,
    contracts: Mapping[str, DriverDef],
    steps: dict[str, StepDef],
) -> BoundLine | list[Problem]:
    """An `OTHERWISE` with its step, which goes into `steps`."""
    matched = match_line(line, registry.sources, contracts)
    if isinstance(matched, Problem):
        return [matched]
    steps[matched.id] = matched
    result = bind_line(line, matched)
    return result if isinstance(result, list) else with_facts(result)


def as_read(text: str | bytes) -> str:
    """A given text as reading it from its file gives it. Raises `UnicodeError` for bytes that
    are not UTF-8."""
    text = text if isinstance(text, str) else text.decode("utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def plan(
    feature: str | Path,
    registry: Registry,
    inputs: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    config: ProjectConfig | None = None,
    root: str | Path = ".",
    dry_run: bool = False,
    overrides: Mapping[str, Any] | None = None,
    sample: int | None = None,
    remote: Remote | None = None,
    recorded: str | None = None,
    executors: Mapping[str, Executor] | None = None,
    text: str | bytes | None = None,
) -> tuple[Plan | None, list[Problem]]:
    """Parse, match, bind and check one flow file. The problems come with the plan.
    `recorded` is the name the flow had when a run that goes on started: it is part of
    the plan's hash. `executors` replaces those of the registry, by instance name. A `text`
    is used instead of what the file holds, which then need not exist."""
    settings = config or registry.config
    path = Path(feature)
    if path.suffix != FEATURE_SUFFIX and path.exists():
        return None, [
            Problem(
                "P005",
                f"Skein flow files end in {FEATURE_SUFFIX}; rename {path} "
                "(skein migrate extension does it for a project)",
                Location(str(path), 1),
            )
        ]
    try:
        text = path.read_text(encoding="utf-8") if text is None else as_read(text)
    except (OSError, UnicodeError) as error:
        return None, [
            Problem(
                "P005",
                f"cannot read {path}: {error}",
                Location(str(path), 1),
                "Give the path of a UTF-8 flow file.",
            )
        ]
    model, syntax = parse(text, registry.keyword_table(), recorded or str(path))
    problems = list(syntax)
    if model is None:
        return None, problems

    environment = env if env is not None else {}
    places = registry.executors if executors is None else executors
    services, found_problems = serve.read(model, registry, environment, overrides)
    problems += found_problems
    contracts = {**registry.contracts, **services.contracts}
    bound, steps, found_problems = bind_lines(model, registry, services.contracts)
    problems += found_problems
    graph = build_graph(model, bound)
    view = _View(model, contracts)
    problems += check_names(model, bound, graph)
    bound = assign_keys(model, bound, graph)
    bound, found_problems = resolve_all(model, bound, build_graph(model, bound))
    problems += found_problems
    handler_given, found_problems = bind_handler(model)
    problems += found_problems + check_start(model)
    handler_given, found_problems = resolve_handler(model, bound, graph, handler_given)
    problems += found_problems
    graph = build_graph(model, bound)
    bound = name_returns(graph)
    info = PlanInfo(model, steps, settings.config, inputs)
    bound, found_problems = fit_returns(build_graph(model, bound), info)
    problems += found_problems
    graph = build_graph(model, bound)
    problems += check_references(graph, info) + check_handler(graph, info, handler_given)
    problems += check_outlines(graph, info)
    problems += check_parallel(graph, model)
    problems += check_secrets(bound, settings.config)
    problems += check_loops(graph)
    problems += check_routes(bound, steps) + check_outputs(graph, info, handler_given)
    problems += check_again(graph)
    problems += check_targets(model) + check_title_once(model)
    problems += check_requires(model, settings)
    problems += check_calls(graph, model)
    problems += check_inputs(bound, inputs or {})
    problems += check_handler_inputs(handler_given, inputs or {}, model.background.location)

    scenario_tags = {scenario.name: scenario.requires for scenario in scenarios_of(model)}
    outlines = {scenario.name: scenario.per for scenario in scenarios_of(model)}
    planned_services, found_problems = serve.place(model, services, settings, places)
    problems += found_problems
    checked: list[BoundLine] = []
    registry.globs = {}
    known = registry.origin.globs if registry.origin is not None else {}

    def check(item: BoundLine, inherited: Mapping[str, Requires | None]) -> BoundLine:
        """A line, or an `OTHERWISE`, with its drivers and its place."""
        nonlocal problems
        step = steps.get(item.step_id or "")
        item, found_problems = resolve_drivers(item, step, contracts)
        problems += found_problems + serve.not_served(item, registry, services)
        item, found_problems = apply_once(item)
        problems += found_problems
        item, found_problems = place_line(item, step, inherited, settings, places)
        problems += check_environment(
            item,
            step,
            contracts,
            settings.drivers,
            environment,
            settings.env_defaults,
            beside_engine(places.get(item.executor or "")),
        )
        problems += found_problems
        problems += check_retry(item, step)
        problems += check_tables(item, step)
        problems += check_cache(item, step)
        problems += check_literal_rules(item, step)
        problems += check_description(item, step)
        if dry_run:
            problems += check_dry_run(item, step, contracts, services.served)
        return resolve_files(item, step, Path(root), known, registry.globs)

    for node, item in enumerate(bound):
        scenario = scenario_tags.get(graph.scenario_of[node])
        tags = {"flow": model.requires, "scenario": scenario}
        item = change_each(item, partial(check, inherited=tags))
        control = item.line.control
        per = outlines.get(control.target) if isinstance(control, Run) else None
        checked.append(dataclasses.replace(item, line_hash=line_hash(item, per)))
    problems += check_paths(
        graph, checked, info, Path(root), remote or Remote(registry, environment, overrides)
    )
    problems += schema_problems(every_line(checked), steps, registry)
    problems += check_kinds(checked, steps, registry.kinds, view)
    # Settings are not part of the plan or its hash; those of the drivers depend on what the
    # caller does with the plan (`Skein._driver_settings`).
    problems += list(resolve_log_service(registry, environment, overrides)[1].problems)
    problems += list(resolve_tracing_service(registry, environment, overrides).resolved.problems)

    start = next((line for line in checked if line.line.kind == "start"), None)
    entry = graph.entry_scenario
    built = Plan(
        feature=model,
        lines=tuple(checked),
        entry=entry,
        start=start,
        required_inputs=required_inputs(
            checked, steps.get(start.step_id or "") if start else None, handler_given
        ),
        sample=sample,
        handler_given=handler_given,
        services=planned_services,
    )
    return seal(built), problems


def steps_of(built: Plan, registry: Registry) -> dict[str, StepDef]:
    """The step definitions the plan's lines resolved to."""
    found = {step.id: step for step in registry.sources.all()}
    lines = every_line(built.lines)
    return {line.step_id: found[line.step_id] for line in lines if line.step_id in found}
