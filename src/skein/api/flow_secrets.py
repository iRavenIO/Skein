"""The names of the variables that hold the secrets of a flow, for a trigger writer (docs/18 ·
Trigger packages). They follow from the project alone: it does not matter which of them this
machine has, so the same project gives the same files everywhere."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from skein.env.settings import PROJECT, env_name
from skein.model.plan import BoundLine, Plan, every_line
from skein.model.settings import SettingDef, leaves
from skein.registry import Registry
from skein.registry.project import ProjectSettings
from skein.registry.remote import Remote
from skein.registry.secrets import config_paths, plan_secrets
from skein.registry.services import address_of, resolve_service
from skein.registry.settings import resolve_binding, resolve_tracing_service, used_bindings
from skein.registry.variables import secret_variables
from skein.sdk.stores import scheme_of
from skein.services.tracing import ADDRESS as TRACING
from skein.storage.store import is_folder

if TYPE_CHECKING:
    from skein.api.planning import Planning


def flow_secrets(sk: Planning, built: Plan, remote: Remote | None) -> tuple[str, ...]:
    """What a run of the flow reads: its lines, its services, the run store, the tracer and the
    URIs that it is given. An optional secret counts too, and a binding that extends another may
    take each secret from either of two variables."""
    registry = sk.registry
    bindings = {*used_bindings(built)}
    found = {*plan_secrets(built, registry)}
    for name in bindings:
        resolved = resolve_binding(registry, name, sk.environment, sk.settings)
        found.update(variable for variable, secret in resolved.variables.items() if secret)
    if remote is not None:
        bindings.update(remote.binding(scheme) for scheme in remote.schemes)
    if not is_folder(sk.store_url):
        bindings.add(registry.config.store_binding or scheme_of(sk.store_url))
    for name in bindings:
        found.update(_of_binding(registry, name))
    for service in built.services:
        if service.name in registry.services:
            defs = registry.services[service.name].settings
            found.update(_variables(address_of(service.name), defs))
            resolved = resolve_service(registry, service.name, sk.environment, sk.settings)
            found.update(variable for variable, secret in resolved.variables.items() if secret)
    found.update(_variables(TRACING, resolve_tracing_service(registry, sk.environment).defs))
    if sk.project_settings is not None:
        found.update(_of_project(every_line(built.lines), sk.project_settings.defs))
    return tuple(sorted(found))


def _variables(address: str, defs: tuple[SettingDef, ...]) -> Iterator[str]:
    for path, setting in leaves(defs):
        if setting.secret:
            yield env_name(".".join([address, *path]))


def _of_binding(registry: Registry, name: str) -> Iterator[str]:
    """The secret settings of a binding, at its own address and at that of the one it extends."""
    binding = registry.config.drivers.get(name)
    if binding is None or name in registry.replaced:
        return
    defs = registry.settings.get(name, ())
    yield from _variables(f"drivers.{name}", defs)
    if binding.extends is not None:
        yield from _variables(f"drivers.{binding.extends}", defs)


def _of_project(lines: Iterable[BoundLine], defs: tuple[SettingDef, ...]) -> Iterator[str]:
    """The secret settings of the project that a line reads, by themselves or in their group."""
    secret = [path for path, setting in leaves(defs) if setting.secret]
    for line in lines:
        for read in config_paths(line):
            for path in secret:
                if path[: len(read)] == read or read[: len(path)] == path:
                    yield env_name(".".join([PROJECT, *path]))


def declared_secrets(
    registry: Registry,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None,
    project: ProjectSettings | None,
) -> list[str]:
    """The values of the secrets that the project declares, as far as they are known, to mask a
    text of other code. A binding or a service that could not be loaded has no contract to say
    which of its variables are secret, so all of them count."""
    found: set[str] = set()
    unknown: list[str] = []  # the addresses without a contract
    for name, binding in registry.config.drivers.items():
        found.update(_of_binding(registry, name))
        contract = registry.contracts.get(name)
        if name not in registry.bindings or contract is None:
            found.update(binding.env_map.values())
            unknown.append(f"drivers.{name}")
            if binding.extends is not None:
                unknown.append(f"drivers.{binding.extends}")
            continue
        resolved = resolve_binding(registry, name, environ, overrides)
        held = secret_variables(resolved, contract.env)
        found.update(held)
        found.update(binding.env_map[one] for one in held if one in binding.env_map)
    for name in registry.config.services:
        if name not in registry.services:
            unknown.append(address_of(name))
            continue
        found.update(_variables(address_of(name), registry.services[name].settings))
        service = resolve_service(registry, name, environ, overrides)
        found.update(variable for variable, secret in service.variables.items() if secret)
    prefixes = tuple(f"{env_name(address)}__" for address in unknown)
    found.update(variable for variable in environ if variable.startswith(prefixes))
    for driver in registry.installed.values():
        found.update(e.removesuffix(":secret") for e in driver.env if e.endswith(":secret"))
    found.update(_variables(TRACING, resolve_tracing_service(registry, environ).defs))
    if project is not None:
        for path, setting in leaves(project.defs):
            if setting.secret:
                found.add(env_name(".".join([PROJECT, *path])))
    return [environ[name] for name in sorted(found) if name in environ]
