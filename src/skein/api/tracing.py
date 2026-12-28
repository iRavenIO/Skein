"""Tracing a run: starts the process that sends its spans (docs/17 · Tracing)."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from skein.engine.exporter import Exporter
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import with_secrets
from skein.registry.settings import resolve_tracing_service
from skein.services.tracing import Tracing, tracer_problems
from skein.storage.mirror import MirroredStore

if TYPE_CHECKING:
    from skein.api.project import Project
    from skein.engine.frames import RunState
    from skein.engine.runtime import EngineRuntime


def tracing_secrets(sk: Project) -> list[str]:
    """The secret values of the tracer's settings, to be masked."""
    environment = sk.environment
    return resolve_tracing_service(sk.registry, environment, sk.settings).secrets(environment)


def unset_tracing_secrets(sk: Project) -> tuple[Problem, ...]:
    """The secrets of the tracer without a value: a warning of `check` and `plan`."""
    resolved = resolve_tracing_service(sk.registry, sk.environment, sk.settings).resolved
    return resolved.missing_secrets


def check_tracing(sk: Project) -> list[Problem]:
    """What the tracer says about its settings, as problems at `[tracing]` (`skein check`)."""
    environment = sk.environment
    tracing = resolve_tracing_service(sk.registry, environment, sk.settings)
    texts = tracer_problems(tracing, environment)
    if not texts:
        return []
    toml = sk.registry.root / "skein.toml"
    written = toml.read_text(encoding="utf-8")
    header = re.search(r"^[ \t]*\[[ \t]*tracing[ \t]*[\].]", written, re.MULTILINE)
    line = written.count("\n", 0, header.start()) + 1 if header else 1
    hint = "Correct [tracing] in skein.toml or the settings of the tracer."
    return [
        Problem("C002", _said(tracing, text), Location(str(toml), line), hint) for text in texts
    ]


def _said(tracing: Tracing, text: str) -> str:
    return f"the tracer {tracing.use}: {text}"


def start_tracing(
    sk: Project, rt: EngineRuntime, state: RunState, secret_values: Sequence[str]
) -> None:
    """Nothing without `[tracing] use`."""
    environment, registry = sk.environment, sk.registry
    tracing = resolve_tracing_service(registry, environment, sk.settings)
    if not tracing.use:
        return
    texts = tracer_problems(tracing, environment)
    if texts:
        said = _said(tracing, "; ".join(texts))
        rt.log(said, logging.WARNING)
        if rt.console is not None:
            rt.console.engine(f"warning: {said}")
    rt.capture_bytes = tracing.max_capture_bytes
    store = rt.store
    found = tracing.resolved
    started_again = (rt.rerun_of or {}).get("from", {}).get("line")
    given = {
        "use": tracing.use,
        "settings": with_secrets(found.values, found.secret_env, environment),
        "secrets": list(secret_values),
        "folder": str(store.root),
        "run": {
            "id": rt.layout.run_id,
            "trace_id": rt.trace_id,
            "started": state.started,
            "name": rt.feature_name(),
            "kept_until": started_again,
        },
    }
    environ = dict(environment)
    if isinstance(store, MirroredStore):
        environ.update(store.worker_settings().env())
    rt.exporter = Exporter(store, tracing.use)
    rt.exporter.start(given, environ, registry.root)
