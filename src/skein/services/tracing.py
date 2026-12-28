"""The tracing service: which tracer the project uses, and its settings, resolved at
`services.tracing` (docs/17 · Tracing)."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from skein.env.masking import Masker
from skein.env.settings import Resolved, from_toml, resolve
from skein.env.tracing import MAX_CAPTURE_BYTES, TracingTable
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import SettingDef, with_secrets
from skein.sdk.settings import settings_defs
from skein.sdk.tracers import config_of, load_tracer

ADDRESS = "services.tracing"
# The parts of an address that can be a password or a token: what stands before `@`, and the
# values of its query.
USERINFO = re.compile(r"(?:^|//)([^/?#\s]*)@")
QUERY = re.compile(r"[?&][^=&#\s]*=([^&#\s]+)")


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


def tracer_problems(tracing: Tracing, environ: Mapping[str, str]) -> list[str]:
    """What the method `problems` of the tracer says about its settings, masked, one line each.
    It is not asked while the settings have a problem that is not a secret without a value."""
    found = tracing.resolved
    if not tracing.use or set(found.problems) - set(found.missing_secrets):
        return []
    tracer, _ = load_tracer(tracing.use)
    if tracer is None or not hasattr(tracer, "problems"):
        return []
    settings = with_secrets(found.values, found.secret_env, environ)
    secret = [*tracing.secrets(environ), *_in_addresses(settings)]
    try:
        texts = tracer.problems(settings)
        if not isinstance(texts, list) or not all(isinstance(text, str) for text in texts):
            raise TypeError("problems must give a list of texts")
    except Exception as error:
        texts = [f"it cannot check its settings: {type(error).__name__}: {error}"]
    mask = Masker(secret).mask
    return [" ".join(mask(text).split()) for text in texts]


def _in_addresses(value: Any) -> Iterator[str]:
    """The passwords and tokens written inside the addresses of the settings."""
    if isinstance(value, Mapping):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _in_addresses(item)
    elif isinstance(value, str):
        users = USERINFO.findall(value)
        parts = [*users, *(user.partition(":")[2] for user in users), *QUERY.findall(value)]
        for part in parts:
            yield from (part, unquote(part))
