"""The settings of the driver bindings a plan uses, resolved (docs/17)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from skein.env.settings import Resolved, resolve
from skein.model.plan import Plan, Problem
from skein.registry import Registry
from skein.services.log import LogSettings, resolve_log


def used_bindings(plan: Plan) -> list[str]:
    """Every driver binding a line of the plan uses, `With` selections included."""
    return sorted({name for line in plan.lines for name in line.drivers.values()})


def config_dir(registry: Registry) -> Path:
    return registry.root / registry.config.config_dir


def resolve_binding(
    registry: Registry,
    name: str,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> Resolved:
    """The settings of one binding, from its YAML file, the environment and its defaults."""
    return resolve(
        registry.settings.get(name, ()),
        f"drivers.{name}",
        config_dir(registry),
        environ,
        overrides,
        toml=str(registry.root / "skein.toml"),
    )


def resolve_bindings(
    registry: Registry,
    names: Iterable[str],
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, Resolved]:
    return {name: resolve_binding(registry, name, environ, overrides) for name in names}


def resolve_log_service(
    registry: Registry,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> tuple[LogSettings, Resolved]:
    """The settings of the log service (`services.log`) and their problems."""
    return resolve_log(registry.root, config_dir(registry), environ, overrides)


def settings_problems(resolved: Mapping[str, Resolved]) -> list[Problem]:
    return [problem for found in resolved.values() for problem in found.problems]
