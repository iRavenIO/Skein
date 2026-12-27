"""What an engine that is a job needs from its instance (docs/16 · The engine as a job): whether
it can run there, and the variables that its lines read."""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from skein.api.placing import line_secrets
from skein.api.stores import beside_name
from skein.engine.runtime import access_of
from skein.env.settings import PROJECT, Resolved, env_name
from skein.executors.base import BaseExecutor
from skein.model.plan import BoundLine, Plan, Problem, change_each, every_line, service_line
from skein.model.protocols import Executor
from skein.model.settings import leaves
from skein.planner.plan import steps_of
from skein.registry.services import address_of
from skein.registry.settings import (
    resolve_binding,
    resolve_log_service,
    resolve_tracing_service,
)
from skein.services.tracing import ADDRESS as TRACING
from skein.storage.store import is_folder

if TYPE_CHECKING:
    from skein.api.planning import Planning
    from skein.api.results import PlanResult

CANNOT = "P051"
# What an engine sets for its own jobs, and what is about this machine.
OWN = ("SKEIN_PROJECT_ROOT", "SKEIN_STORE_SETTINGS", "SKEIN_LOCK_HASH")


def usable(sk: Planning, on: str) -> Problem | None:
    """Why the engine cannot run on this instance."""

    def problem(message: str, hint: str) -> Problem:
        return Problem(CANNOT, f"--on {on}: {message}", None, hint)

    executor = sk.registry.executors.get(on)
    if executor is None:
        known = ", ".join(sk.registry.executors) or "none"
        return problem(
            "no executor instance has this name", f"The instances of this project: {known}."
        )
    if is_folder(sk.store_url):
        return problem(
            f"the run store is the folder {sk.runs_dir()}, which only this machine sees",
            "Give [store] a url that the instance can reach, and do not replace it with --runs.",
        )
    if access_of(executor) != "sync":
        return problem(
            'its workers need a shared folder (store = "direct"), and an engine elsewhere has none',
            f'Write store = "sync" in [executors.{on}], if its type can do that.',
        )
    if sk.settings:
        return problem(
            "settings given in Python do not reach the engine there",
            "Write them in the settings files, or in the environment.",
        )
    return None


@dataclass(frozen=True)
class Needs:
    """The variables that the job of the engine gets from its instance."""

    names: tuple[str, ...]
    secrets: tuple[str, ...]


def beside(sk: Planning, line: BoundLine, on: str) -> bool:
    """Whether the jobs of a line run on the machine of the engine, when that is on `on`."""
    if line.executor == beside_name(on):
        return True
    executor = sk.registry.executors.get(line.executor or "")
    return executor is not None and access_of(executor) == "direct"


def needs_of(sk: Planning, planned: PlanResult, resolved: Mapping[str, Resolved], on: str) -> Needs:
    """What the environment of the engine must have: the settings that are given as variables, and
    all that the lines beside it read."""
    built = planned.plan
    assert built is not None
    registry, environment = sk.registry, sk.environment
    executors = registry.executors
    names: list[str] = []
    secrets: list[str] = []
    steps = steps_of(built, registry)
    served = {service.name for service in built.services}
    for line in (*every_line(built.lines), *map(service_line, built.services)):
        if not beside(sk, line, on):
            continue
        secrets += line_secrets(sk, registry, built, line, resolved, executors)
        step = steps.get(line.step_id or "")
        names += (declared.split(":")[0] for declared in (step.env if step else ()))
        for name in (name for name in line.drivers.values() if name not in served):
            names += resolved.get(name, Resolved()).variables
            mapped = registry.config.drivers[name].env_map
            declared_there = (d.split(":")[0] for d in registry.contracts[name].env)
            names += (mapped.get(d, d) for d in declared_there)
    for service in built.services:
        if beside(sk, service_line(service), on):
            names += resolved.get(address_of(service.name), Resolved()).variables
    if planned.remote is not None:  # the engine asks for the URIs of the run itself
        for scheme in {uri.split("://", 1)[0].lower() for uri in planned.remote.fingerprints}:
            name = planned.remote.binding(scheme)
            if name in registry.contracts:
                found = resolve_binding(registry, name, environment)
                secrets += [*found.secret_env.values(), *found.unset_env.values()]
    secrets += resolve_log_service(registry, environment)[1].secret_env.values()
    tracer = resolve_tracing_service(registry, environment).resolved
    secrets += [*tracer.secret_env.values(), *tracer.unset_env.values()]
    if (access := sk.store_access()) is not None:  # the engine opens the store itself
        secrets += access.secret_env.values()
    hidden = {*_secret_settings(sk), *_declared_secrets(sk)}
    names += (
        name
        for name in environment
        if name.startswith("SKEIN_")
        and not name.startswith("SKEIN_TEST_")
        and name not in hidden
        and name not in OWN
    )
    secret = tuple(dict.fromkeys(secrets))
    return Needs(tuple(dict.fromkeys([*names, *secret])), secret)


def _secret_settings(sk: Planning) -> set[str]:
    """The variables of all secret settings: only those that a line reads leave this machine."""
    addresses = {f"drivers.{name}": defs for name, defs in sk.registry.settings.items()}
    addresses.update({address_of(n): s.settings for n, s in sk.registry.services.items()})
    addresses[TRACING] = resolve_tracing_service(sk.registry, sk.environment).defs
    if sk.project_settings is not None:
        addresses[PROJECT] = sk.project_settings.defs
    return {
        env_name(".".join([address, *path]))
        for address, defs in addresses.items()
        for path, setting in leaves(defs)
        if setting.secret
    }


def elsewhere(executors: Mapping[str, Executor]) -> dict[str, Executor]:
    """The executors as the planner may see them here: the environment of an engine that runs
    elsewhere is not that of this process, and `placed` asks for it."""
    found = {name: copy.copy(executor) for name, executor in executors.items()}
    for executor in found.values():
        if isinstance(executor, BaseExecutor):
            executor.engine_environment = False
    return found


def _declared_secrets(sk: Planning) -> set[str]:
    """The secrets that any step or driver contract of the project declares."""
    registry, mark = sk.registry, ":secret"
    found = {d.removesuffix(mark) for s in registry.sources.all() for d in s.env if mark in d}
    for name, binding in registry.config.drivers.items():
        contract = registry.contracts.get(name)
        for declared in contract.env if contract is not None else ():
            if mark in declared:
                variable = declared.removesuffix(mark)
                found.add(binding.env_map.get(variable, variable))
    return found


def on_instance(sk: Planning, built: Plan, on: str) -> Plan:
    """The plan with the lines beside the engine on its instance: what they need must be there."""

    def moved(line: BoundLine) -> BoundLine:
        return dataclasses.replace(line, executor=on) if beside(sk, line, on) else line

    lines = (change_each(line, moved) for line in built.lines)
    services = (
        dataclasses.replace(service, executor=on)
        if beside(sk, service_line(service), on)
        else service
        for service in built.services
    )
    return dataclasses.replace(built, lines=tuple(lines), services=tuple(services))
