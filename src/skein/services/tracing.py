"""The tracing service: which tracer the project uses, and its settings, resolved at
`services.tracing` (docs/17 · Tracing)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from skein.env.settings import Resolved, from_toml, resolve
from skein.env.tracing import MAX_CAPTURE_BYTES, TracingTable
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import SettingDef
from skein.sdk.settings import settings_defs
from skein.sdk.tracers import config_of, load_tracer

ADDRESS = "services.tracing"


@dataclass(frozen=True)
class Tracing:
    """What a run needs to be traced. Without `use` nothing starts."""

    use: str = ""
    max_capture_bytes: int = MAX_CAPTURE_BYTES
    defs: tuple[SettingDef, ...] = ()
    resolved: Resolved = field(default_factory=Resolved)

    def secrets(self, environ: Mapping[str, str]) -> list[str]:
        """The secret values, to be masked."""
        return [environ[name] for name in self.resolved.secret_env.values() if name in environ]


def resolve_tracing(
    table: TracingTable,
    root: Path,
    config_dir: Path,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> Tracing:
    """The tracer's settings: its YAML file, then the environment, then `[tracing]`, then the
    defaults. The problems found are in `resolved`."""
    if not table.use:
        return Tracing()
    toml = str(root / "skein.toml")
    tracer, reason = load_tracer(table.use)
    if tracer is None:
        hint = "Install the package of the tracer, or correct [tracing] use."
        problem = Problem("C002", f"tracing.use: {reason}", Location(toml, 1), hint)
        return Tracing(table.use, table.max_capture_bytes, (), Resolved(problems=(problem,)))
    config = config_of(tracer)
    defs = settings_defs(config) if config is not None else ()
    base = from_toml(defs, table.settings, ADDRESS, toml, table="tracing")
    found = resolve(defs, ADDRESS, config_dir, environ, overrides, toml=toml, base=base)
    found = replace(found, problems=(*base.resolved.problems, *found.problems))
    return Tracing(table.use, table.max_capture_bytes, defs, found)
