"""What the lines of a plan need where they run: the settings of their drivers, their secrets, and
a store that their workers can reach."""

from __future__ import annotations

import dataclasses
from collections.abc import Collection, Container, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from skein.api.results import ConfigEntry
from skein.api.stores import beside_name
from skein.env.settings import Resolved, env_name
from skein.model.plan import BoundLine, Plan, Problem, change_each, every_line, service_line
from skein.model.protocols import Executor
from skein.planner.plan import steps_of
from skein.planner.secrets import beside_engine, declared_secrets, missing_there
from skein.registry import Registry
from skein.registry.secrets import secrets_of
from skein.registry.services import address_of, resolve_service
from skein.registry.settings import (
    missing_secrets,
    resolve_binding,
    settings_problems,
    used_bindings,
)
from skein.storage.once import RECORD_ONCE_ID
from skein.storage.store import is_folder

if TYPE_CHECKING:
    from skein.api.project import Project

NO_SHARED_STORE = "P050"
SECRET = ":secret"  # after the name of a variable that a step or a contract declares
ENVIRONMENT = "the engine's environment"


@dataclass(frozen=True)
class Placed:
    """The settings of the drivers, by binding, and of the services, by address, and what is wrong
    with the places."""

    resolved: dict[str, Resolved]
    absent: tuple[Problem, ...] = ()  # secrets that lines beside the engine read and it lacks
    elsewhere: tuple[Problem, ...] = ()

    @property
    def problems(self) -> list[Problem]:
        """All that stops a run."""
        return [
            *settings_problems(self.resolved),
            *(p for p in self.absent if p not in missing_secrets(self.resolved)),
            *self.elsewhere,
        ]


def placed(
    project: Project,
    built: Plan,
    registry: Registry,
    executors: Mapping[str, Executor],
    numbers: Container[int] | None = None,
) -> Placed:
    """Look at the lines with these numbers, or at all. A secret that the engine lacks is no
    problem for a line whose executor has it."""
    resolved = project._driver_settings(built, registry, numbers)
    every = every_line(built.lines)
    lines = [ln for ln in every if numbers is None or ln.line.location.line in numbers]
    away = [line for line in lines if not beside_engine(executors.get(line.executor or ""))]
    here = {line.line.location.line for line in lines if line not in away}
    if away:
        needed = set(used_bindings(built, here))
        for name in resolved.keys() - needed:
            users = {line.executor for line in away if name in line.drivers.values()}
            tables = [secrets_table(executors.get(user or "")) for user in users]
            resolved[name] = _without_absent(resolved[name], tables)
    services = {
        address_of(service.name): resolve_service(
            registry, service.name, project.environment, project.settings
        )
        for service in built.services
    }
    for service in built.services:
        executor = executors.get(service.executor or "")
        if not beside_engine(executor):
            key = address_of(service.name)
            services[key] = _without_absent(services[key], [secrets_table(executor)])
            away.append(service_line(service))
    resolved.update(services)
    absent = [*missing_secrets(resolved), *_absent_settings(project, built, here)]
    wrong = _unreachable(project, [*lines, *map(service_line, built.services)], executors)
    if away:
        wrong += missing_there(
            [
                (line, line_secrets(project, registry, built, line, resolved, executors))
                for line in away
            ],
            executors,
        )
    return Placed(resolved, tuple(absent), tuple(wrong))


def secrets_table(executor: Executor | None) -> Collection[str]:
    """The names in `[executors.<name>.secrets]`: what the instance is said to have."""
    config = getattr(executor, "config", None)
    if config is None or beside_engine(executor):
        return ()
    names: Collection[str] = config.secrets
    return names


def _without_absent(found: Resolved, tables: Collection[Collection[str]]) -> Resolved:
    """Settings whose missing secrets are somewhere else: the worker reads them there. An
    optional one is read there when the tables of all instances that use it name it."""
    optional = {
        path: next(name for name in names if all(name in table for table in tables))
        for path, names in found.optional_env.items()
        if tables and any(all(name in table for table in tables) for name in names)
    }
    return dataclasses.replace(
        found,
        problems=tuple(p for p in found.problems if p not in found.missing_secrets),
        missing_secrets=(),
        secret_env={**found.secret_env, **found.unset_env, **optional},
    )


def _absent_settings(project: Project, built: Plan, numbers: Container[int]) -> list[Problem]:
    """The secret project settings without a value that these lines read."""
    if project.project_settings is None:
        return []
    read = {
        variable
        for line in every_line(built.lines)
        if line.line.location.line in numbers
        for variable in secrets_of(line, project.config.config)
    }
    missing = project.project_settings.resolved.missing_secrets
    return [p for p in missing if env_name(p.message.split(" ", 1)[0]) in read]


def line_secrets(
    project: Project,
    registry: Registry,
    built: Plan,
    line: BoundLine,
    resolved: Mapping[str, Resolved],
    executors: Mapping[str, Executor],
) -> list[str]:
    """The names of all secrets that the workers of a line need."""
    steps = steps_of(built, registry)
    maps = {name: binding.env_map for name, binding in registry.config.drivers.items()}
    found = declared_secrets(line, steps.get(line.step_id or ""), registry.contracts, maps)
    own = [address_of(s.name) for s in built.services if s.location == line.line.location]
    for name in (*line.drivers.values(), *own):
        settings = resolved.get(name) or Resolved()
        found += settings.secret_env.values()
        found += (variable for variable, secret in settings.variables.items() if secret)
    found += secrets_of(line, project.config.config)
    once = line.line.sublines.once is not None or line.step_id == RECORD_ONCE_ID
    if once or getattr(executors.get(line.executor or ""), "access", "direct") == "sync":
        access = project.store_access()
        found += access.secret_env.values() if access is not None else ()
    return found


def _unreachable(
    project: Project, lines: list[BoundLine], executors: Mapping[str, Executor]
) -> list[Problem]:
    """An instance whose workers share no folder, and a run store that is a folder."""
    if not is_folder(project.store_url):
        return []
    names = dict.fromkeys(line.executor for line in lines if line.executor is not None)
    return [
        Problem(
            NO_SHARED_STORE,
            f"the workers of executor {name} share no folder with the engine, but the run store "
            f"is the folder {project.runs_dir()}",
            hint="Give [store] a url that they can reach, and do not replace it with --runs.",
        )
        for name in names
        if getattr(executors.get(name), "access", "direct") == "sync"
    ]


def secret_names_of(project: Project) -> list[str]:
    """Every variable that can hold a secret of the project: of its drivers and settings, of its
    steps and of its run store."""
    registry, environment = project.registry, project.environment
    found: list[str] = []
    for name, binding in registry.config.drivers.items():
        own = resolve_binding(registry, name, environment, project.settings)
        found += [*own.secret_env.values(), *own.unset_env.values()]
        found += (names[0] for names in own.optional_env.values())
        found += (variable for variable, secret in own.variables.items() if secret)
        contract = registry.contracts.get(name)
        for declared in contract.env if contract is not None else ():
            if declared.endswith(SECRET):
                variable = declared.removesuffix(SECRET)
                found.append(binding.env_map.get(variable, variable))
    for name in registry.services:
        own = resolve_service(registry, name, environment, project.settings)
        found += [*own.secret_env.values(), *own.unset_env.values()]
        found += (names[0] for names in own.optional_env.values())
        found += (variable for variable, secret in own.variables.items() if secret)
    if project.project_settings is not None:
        own = project.project_settings.resolved
        found += [*own.secret_env.values(), *own.unset_env.values()]
    for step in registry.sources.all():
        found += (d.removesuffix(SECRET) for d in step.env if d.endswith(SECRET))
    access = project.store_access()
    found += access.secret_env.values() if access is not None else ()
    return sorted(set(found))


def instance_secrets(project: Project) -> list[ConfigEntry]:
    """For each executor instance where its workers get each secret from (`skein config`)."""
    known, environment = secret_names_of(project), project.environment
    found = []
    for instance, executor in project.registry.executors.items():
        table = secrets_table(executor)
        for name in sorted({*known, *table}):
            source = f"[executors.{instance}.secrets]" if name in table else ENVIRONMENT
            value = "***" if name in table or environment.get(name) else None
            address = f"executors.{instance}.secrets.{name}"
            found.append(ConfigEntry(address, "str", value, source, True, ""))
    return found


def beside_engine_at(built: Plan, on: str) -> Plan:
    """The plan with the lines without tags beside the engine, which runs on the instance `on`.
    Its hash is that of the plan as it was made: where the engine is changes no line."""

    def moved(line: BoundLine) -> BoundLine:
        if line.executor is None or line.tags:
            return line
        return dataclasses.replace(line, executor=beside_name(on), settings={})

    lines = (change_each(line, moved) for line in built.lines)
    services = (
        dataclasses.replace(service, executor=beside_name(on), settings={})
        if service.executor is not None and not service.tags
        else service
        for service in built.services
    )
    return dataclasses.replace(built, lines=tuple(lines), services=tuple(services))
