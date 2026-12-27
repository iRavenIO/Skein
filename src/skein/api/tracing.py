"""Tracing a run: starts the process that sends its spans (docs/17 · Tracing)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from skein.engine.exporter import Exporter
from skein.model.settings import with_secrets
from skein.registry.settings import resolve_tracing_service
from skein.storage.mirror import MirroredStore

if TYPE_CHECKING:
    from skein.api.project import Project
    from skein.engine.frames import RunState
    from skein.engine.runtime import EngineRuntime


def tracing_secrets(sk: Project) -> list[str]:
    """The secret values of the tracer's settings, to be masked."""
    environment = sk.environment
    return resolve_tracing_service(sk.registry, environment, sk.settings).secrets(environment)


def start_tracing(
    sk: Project, rt: EngineRuntime, state: RunState, secret_values: Sequence[str]
) -> None:
    """Nothing without `[tracing] use`."""
    environment, registry = sk.environment, sk.registry
    tracing = resolve_tracing_service(registry, environment, sk.settings)
    if not tracing.use:
        return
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
