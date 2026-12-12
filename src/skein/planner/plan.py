"""Turn a feature file into a checked Plan."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from skein.env.config import ProjectConfig
from skein.language.parser import parse
from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Feature, Location, scenarios_of
from skein.model.plan import BoundLine, Plan, Problem, seal
from skein.planner.bind import bind_line
from skein.planner.checks import (
    check_cache,
    check_calls,
    check_description,
    check_dry_run,
    check_environment,
    check_inputs,
    check_kinds,
    check_literal_rules,
    check_loops,
    check_names,
    check_retry,
    check_routes,
    check_tables,
    check_targets,
    place_line,
    required_inputs,
    resolve_drivers,
)
from skein.planner.dataflow import PlanInfo, check_references
from skein.planner.graph import build_graph
from skein.planner.match import match_line
from skein.planner.outline import check_outlines
from skein.planner.scopes import assign_keys, resolve_all
from skein.planner.stops import line_hash
from skein.planner.validation import resolve_files
from skein.registry import Registry
from skein.registry.settings import resolve_bindings, resolve_log_service, settings_problems


@dataclass(frozen=True)
class _View:
    """What a kind sees of the plan while it is being checked."""

    feature: Feature
    contracts: Mapping[str, DriverDef]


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
) -> tuple[Plan | None, list[Problem]]:
    """Parse, match, bind and check one feature file. The problems come with the plan."""
    settings = config or registry.config
    path = Path(feature)
    try:
        text = path.read_text()
    except (OSError, UnicodeError) as error:
        return None, [
            Problem(
                "P005",
                f"cannot read {path}: {error}",
                Location(str(path), 1),
                "Give the path of a UTF-8 feature file.",
            )
        ]
    model, syntax = parse(text, registry.keyword_table(), str(path))
    problems = list(syntax)
    if model is None:
        return None, problems

    steps: dict[str, StepDef] = {}
    bound: list[BoundLine] = []
    written = [line for scenario in scenarios_of(model) for line in scenario.lines]
    for line in [*written, *model.background.watch_lines]:
        found: StepDef | None = None
        if line.control is None:
            matched = match_line(line, registry.sources)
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

    graph = build_graph(model, bound)
    view = _View(model, registry.contracts)
    problems += check_names(model, bound, graph)
    bound = assign_keys(model, bound, graph)
    bound, found_problems = resolve_all(model, bound, build_graph(model, bound))
    problems += found_problems
    graph = build_graph(model, bound)
    info = PlanInfo(model, steps, settings.config, inputs)
    problems += check_references(graph, info)
    problems += check_outlines(graph, info)
    problems += check_loops(graph)
    problems += check_routes(bound, steps)
    problems += check_targets(model)
    problems += check_calls(graph, model)
    problems += check_inputs(bound, inputs or {})

    scenario_tags = {scenario.name: scenario.tags for scenario in scenarios_of(model)}
    environment = env if env is not None else {}
    checked: list[BoundLine] = []
    for node, item in enumerate(bound):
        step = steps.get(item.step_id or "")
        item, found_problems = resolve_drivers(item, step, registry.contracts)
        problems += found_problems
        problems += check_environment(
            item, step, registry.contracts, settings.drivers, environment, settings.env_defaults
        )
        inherited = (*model.tags, *scenario_tags.get(graph.scenario_of[node], ()))
        item, found_problems = place_line(item, step, inherited, settings, registry.executors)
        problems += found_problems
        problems += check_retry(item, step)
        problems += check_tables(item, step)
        problems += check_cache(item, step)
        problems += check_literal_rules(item, step)
        problems += check_description(item, step)
        if dry_run:
            problems += check_dry_run(item, step, registry.contracts)
        item, found_problems = resolve_files(item, step, Path(root))
        problems += found_problems
        checked.append(dataclasses.replace(item, line_hash=line_hash(item)))
    problems += check_kinds(checked, steps, registry.kinds, view)
    # Settings of every binding the plan uses; they are not part of the plan or its hash.
    used = sorted({name for item in checked for name in item.drivers.values()})
    resolved = resolve_bindings(registry, used, environment, overrides)
    problems += settings_problems(resolved)
    problems += list(resolve_log_service(registry, environment, overrides)[1].problems)

    start = next((line for line in checked if line.line.kind == "start"), None)
    entry = graph.entry_scenario
    built = Plan(
        feature=model,
        lines=tuple(checked),
        entry=entry,
        start=start,
        required_inputs=required_inputs(checked, steps.get(start.step_id or "") if start else None),
        sample=sample,
    )
    return seal(built), problems


def steps_of(built: Plan, registry: Registry) -> dict[str, StepDef]:
    """The step definitions the plan's lines resolved to."""
    found = {step.id: step for step in registry.sources.all()}
    return {line.step_id: found[line.step_id] for line in built.lines if line.step_id in found}
