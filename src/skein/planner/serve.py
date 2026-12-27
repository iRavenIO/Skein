"""The services of a flow: its `SERVE` lines, their contracts and their places (docs/17 ·
Services of a run)."""

from __future__ import annotations

import difflib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from skein.env.config import ProjectConfig
from skein.model.definitions import DriverDef
from skein.model.feature import Feature, Requires, scenarios_of
from skein.model.plan import BoundLine, PlannedService, Problem, service_line
from skein.model.protocols import Executor
from skein.planner.checks import place_line
from skein.registry import Registry
from skein.registry.services import contract_of, resolve_service

UNKNOWN_SERVICE = "P053"
NOT_SERVED = "P054"
NO_CONTRACT = "P055"


@dataclass(frozen=True)
class Services:
    """What the plan knows of the services before it looks at the lines."""

    # Of every service that a line or a `SERVE` names, also of one that is not served.
    contracts: dict[str, DriverDef] = field(default_factory=dict)
    served: tuple[str, ...] = ()  # those of `BACKGROUND` that the run starts


def read(
    model: Feature,
    registry: Registry,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None,
) -> tuple[Services, list[Problem]]:
    problems: list[Problem] = []
    served = []
    for serve in model.background.serves:
        if serve.name not in registry.config.services:
            known = sorted(registry.config.services)
            close = difflib.get_close_matches(serve.name, known, n=1)
            hint = f"Did you mean [{close[0]}]?" if close else f"Add [services.{serve.name}]."
            text = f"no service is named {serve.name} in skein.toml"
            problems.append(Problem(UNKNOWN_SERVICE, text, serve.location, hint))
        elif serve.name in registry.services and serve.name not in registry.config.drivers:
            served.append(serve.name)  # a driver binding of this name replaces it for one run
    contracts = {}
    mentioned = {
        name
        for scenario in scenarios_of(model)
        for line in (*scenario.lines, *model.background.watch_lines)
        for part in (line, line.sublines.otherwise, scenario.otherwise)
        if part is not None
        for item in part.sublines.withs
        for name in item.names
    }
    for name in registry.services:
        if name not in served and (name not in mentioned or name in registry.config.drivers):
            continue
        resolved = resolve_service(registry, name, environ, overrides)
        try:
            contracts[name] = contract_of(registry, name, resolved)
        except Exception as error:  # its own code
            if any(p not in resolved.missing_secrets for p in resolved.problems):
                continue  # the settings are reported, and the contract may follow from them
            at = next((s.location for s in model.background.serves if s.name == name), None)
            text = f"cannot tell which contract the service {name} serves: {error}"
            hint = 'Its `contract` is a name such as "forecast", or "module:Class".'
            problems.append(Problem(NO_CONTRACT, text, at, hint))
    return Services(contracts, tuple(served)), problems


def not_served(bound: BoundLine, registry: Registry, services: Services) -> list[Problem]:
    """A line that uses a service which the flow does not ask for."""
    names = [
        name
        for name in dict.fromkeys(bound.drivers.values())
        if name in registry.services
        and name not in services.served
        and name not in registry.config.drivers
    ]
    return [
        Problem(
            NOT_SERVED,
            f"{name} is a service, and BACKGROUND does not serve it",
            bound.line.location,
            f"Write in BACKGROUND: SERVE [{name}]",
        )
        for name in names
    ]


def place(
    model: Feature,
    services: Services,
    config: ProjectConfig,
    executors: Mapping[str, Executor],
) -> tuple[tuple[PlannedService, ...], list[Problem]]:
    """Each service with its instance, by the rule of every job: the first that offers its tags
    and those of the project. What the flow requires is for its lines."""
    found: list[PlannedService] = []
    problems: list[Problem] = []
    for serve in model.background.serves:
        if serve.name not in services.served:
            continue
        table, at = config.services[serve.name], serve.location or model.location
        contract = services.contracts.get(serve.name)
        planned = PlannedService(serve.name, table.use, contract.name if contract else "", at)
        own = {"service": Requires(table.requires, at)}
        line, wrong = place_line(service_line(planned), None, own, config, executors)
        problems += wrong
        found.append(
            PlannedService(
                planned.name,
                planned.use,
                planned.contract,
                planned.location,
                line.tags,
                line.executor,
                line.settings,
                line.not_enforced,
                table.ready_timeout_s,
            )
        )
    return tuple(found), problems
