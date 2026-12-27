"""The services of a project: their classes and their resolved settings (docs/17 · Services of a
run)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.env.config import DriverBinding, ProjectConfig
from skein.env.services import ServiceTable
from skein.env.settings import Resolved, from_toml, resolve, settings_file
from skein.model.definitions import DriverDef
from skein.model.settings import SettingDef
from skein.registry.bindings import driver_contract
from skein.registry.discover import load_driver_contracts
from skein.registry.variables import with_variables
from skein.sdk.services import load_service, make_service, settings_of
from skein.sdk.settings import NoValue, settings_defs

if TYPE_CHECKING:
    from skein.registry import Registry


@dataclass(frozen=True)
class ServiceDef:
    """A service of the project: its table, its class and the schema of its settings."""

    table: ServiceTable
    cls: type
    settings: tuple[SettingDef, ...]


def _definition(table: ServiceTable, root: Path) -> ServiceDef:
    cls = load_service(table.use, root)
    config = settings_of(cls)
    return ServiceDef(table, cls, settings_defs(config) if config else ())


def load_services(
    tables: Mapping[str, ServiceTable], root: Path, problem: Callable[[str], None]
) -> dict[str, ServiceDef]:
    found = {}
    for name, table in tables.items():
        try:
            found[name] = _definition(table, root)
        except Exception as error:
            problem(f"cannot use service {name}: {error}")
    return found


def address_of(name: str) -> str:
    return f"services.{name}"


def contract_of(registry: Registry, name: str, resolved: Resolved) -> DriverDef:
    """The driver contract that a service serves. Its driver needs no variable: `binding` gives
    what it needs."""
    named = _contract_name(registry.services[name].cls, resolved)
    return replace(_contract(named, registry.known_contracts, registry.root), env=())


def _contract_name(cls: type, resolved: Resolved) -> str:
    """What the service says with these settings. A secret is never read for it."""
    secret = [*resolved.secret_env, *resolved.unset_env]
    return make_service(cls, resolved.values, without=secret).contract


def _contract(name: str, known: Mapping[str, DriverDef], root: Path) -> DriverDef:
    if ":" in name:
        return driver_contract(DriverBinding(name), root).contract()
    if name not in known:
        raise ValueError(f"no installed driver package offers {name!r}, and no binding does")
    return known[name]


def replacement(
    config: ProjectConfig,
    name: str,
    use: str,
    root: Path,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> DriverBinding:
    """The driver binding that `--driver <service>=<use>` puts in place of a service, which then
    does not start. A fake gets the contract of the service: the one that its class names, or
    the one that follows from its settings."""
    if not use.startswith("fake:"):
        return DriverBinding(use, replaced=True)
    service = _definition(config.services[name], root)
    contract = getattr(service.cls, "contract", None)
    try:
        if not isinstance(contract, str):
            resolved = _resolved(service, root, config.config_dir, environ, overrides)
            # A wrong value counts as the default, which can mean another contract.
            wrong = [p.message for p in resolved.problems if p not in resolved.missing_secrets]
            if wrong:
                raise ValueError("; ".join(wrong))
            contract = _contract_name(service.cls, resolved)
        known = _contract(contract, _known(contract, config, root), root)
    except Exception as error:  # its own code
        secret = "it follows from the secret setting " if isinstance(error, NoValue) else ""
        text = f"--driver {name}: cannot tell which contract the service serves: {secret}{error}"
        raise ValueError(text) from error
    return DriverBinding(use, contract=known.name, replaced=True)


def _known(name: str, config: ProjectConfig, root: Path) -> dict[str, DriverDef]:
    """What `Registry.known_contracts` has for this name, before there is a registry."""
    found = load_driver_contracts([])
    if name in config.drivers:
        with suppress(Exception):  # the registry reports a binding that cannot be used
            found[name] = driver_contract(config.drivers[name], root).contract()
    return found


def resolve_service(
    registry: Registry,
    name: str,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> Resolved:
    """The settings of a service, like those of a driver: its YAML file, then the environment,
    then its table in `skein.toml`, then the defaults; and the variables that they name."""
    service, root, config = registry.services[name], registry.root, registry.config
    found = _resolved(service, root, config.config_dir, environ, overrides)
    address = address_of(name)
    files = {
        "": str(settings_file(address, root / config.config_dir)),
        "from skein.toml": str(root / "skein.toml"),
    }
    return with_variables(found, address, service.settings, environ, config.env_defaults, files)


def _resolved(
    service: ServiceDef,
    root: Path,
    config_dir: str | Path,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None,
) -> Resolved:
    address, toml = address_of(service.table.name), str(root / "skein.toml")
    base = from_toml(service.settings, service.table.settings, address, toml)
    found = resolve(
        service.settings, address, root / config_dir, environ, overrides, toml=toml, base=base
    )
    return replace(found, problems=(*base.resolved.problems, *found.problems))
