"""The settings of the driver bindings a plan uses, resolved (docs/17)."""

from __future__ import annotations

import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from skein.env.settings import Base, Resolved, resolve, settings_file
from skein.model.feature import Location
from skein.model.plan import Plan, Problem, every_line
from skein.model.settings import CAPTURES, with_call_settings
from skein.registry import Registry
from skein.registry.variables import with_variables
from skein.services.log import LogSettings, resolve_log
from skein.services.tracing import Tracing, resolve_tracing


def used_bindings(plan: Plan, lines: Container[int] | None = None) -> list[str]:
    """Every driver binding a line of the plan uses, `With` selections included; with
    `lines`, of the lines with these numbers only. A service has settings of another address."""
    services = {service.name for service in plan.services}
    return sorted(
        {
            name
            for line in every_line(plan.lines)
            if lines is None or line.line.location.line in lines
            for name in line.drivers.values()
            if name not in services
        }
    )


def default_capture(registry: Registry, contract: str) -> str:
    """What a tracer gets of the calls of a binding that does not say it: all of a model's, since
    the prompt and the answer are what one looks for there (docs/17 · Tracing)."""
    model = registry.known_contracts.get("model")
    return "full" if model is not None and model.name == contract else "meta"


def config_dir(registry: Registry) -> Path:
    return registry.root / registry.config.config_dir


def resolve_binding(
    registry: Registry,
    name: str,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> Resolved:
    """The settings of one binding, from its YAML file, the environment and its defaults.
    A binding replaced by a fake has none: no file and no variable is read."""
    if name in registry.replaced:
        return Resolved()
    address = f"drivers.{name}"
    defs = registry.settings.get(name) or with_call_settings(())
    if name in registry.contracts:
        usual = default_capture(registry, registry.contracts[name].name)
        defs = tuple(replace(d, default=usual) if d.name == "capture" else d for d in defs)
    folder, toml = config_dir(registry), str(registry.root / "skein.toml")
    binding = registry.config.drivers.get(name)
    extends = binding.extends if binding is not None else None
    base = None
    if extends is not None:  # its own settings count, also when a fake replaces it
        given = resolve(defs, f"drivers.{extends}", folder, environ, overrides, toml=toml)
        base = Base(extends, given, f"drivers.{extends}")
    found = resolve(defs, address, folder, environ, overrides, toml=toml, base=base)
    problems = [
        Problem(
            "C005",
            f"{address}.{setting}: {found.values[setting]} is less than {least}",
            Location(str(settings_file(address, config_dir(registry))), 1),
            f"Write {least} or more.",
        )
        for setting, least in (
            ("call_retries", 1),
            ("call_retry_max_wait_s", 0),
            ("max_concurrent", 0),
        )
        if _below(found.values.get(setting), least)
    ]
    if found.values.get("capture", CAPTURES[0]) not in CAPTURES:
        problems.append(
            Problem(
                "C005",
                f"{address}.capture: {found.values['capture']!r} is not a kind of capture",
                Location(str(settings_file(address, config_dir(registry))), 1),
                f"Write {' or '.join(CAPTURES)}.",
            )
        )
    if base is not None:
        # What is wrong in the base counts only where this binding has no value of its own.
        wrong = {k for k, v in base.resolved.sources.items() if v == "missing"} - _own(found)
        problems += [
            p
            for p in base.resolved.problems
            if p.code != "C003" and (p.code not in ("C004", "C005") or _names(p, extends, wrong))
        ]
    if binding is not None and binding.use.startswith("fake:"):
        # Its answers are scripted: they are tried once and wait for no slot (docs/08).
        left_out = {*dict(LEAST), *({"capture"} - _own(found))}
        values = {k: v for k, v in found.values.items() if k not in left_out}
        found = replace(found, values=values)
    found = replace(found, problems=(*found.problems, *problems))
    files = {"": str(settings_file(address, folder))}
    return with_variables(found, address, defs, environ, registry.config.env_defaults, files)


# The lowest value of the settings every binding has.
LEAST = (("call_retries", 1), ("call_retry_max_wait_s", 0), ("max_concurrent", 0))


def _own(found: Resolved) -> set[str]:
    return {name for name, source in found.sources.items() if source in ("file", "env")}


def _names(problem: Problem, binding: str | None, settings: set[str]) -> bool:
    """Whether the problem is about one of these settings of the binding."""
    return any(
        re.match(rf"{re.escape(f'drivers.{binding}.{name}')}\b", problem.message)
        for name in settings
    )


def _below(value: Any, least: int) -> bool:
    return isinstance(value, int | float) and value < least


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


def resolve_tracing_service(
    registry: Registry,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> Tracing:
    """The tracer of the project and its settings (`services.tracing`), with their problems."""
    table = registry.config.tracing
    return resolve_tracing(table, registry.root, config_dir(registry), environ, overrides)


def settings_problems(resolved: Mapping[str, Resolved]) -> list[Problem]:
    return list(dict.fromkeys(p for found in resolved.values() for p in found.problems))


def missing_secrets(resolved: Mapping[str, Resolved]) -> list[Problem]:
    """The problems of `settings_problems` that are a secret without a value."""
    return [problem for found in resolved.values() for problem in found.missing_secrets]
