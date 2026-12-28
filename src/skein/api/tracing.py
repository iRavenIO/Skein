"""Tracing a run: starts the process that sends its spans (docs/17 · Tracing)."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Mapping, Sequence
from inspect import getattr_static
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from skein.engine.exporter import Exporter, check_settings
from skein.env.masking import Masker
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import with_secrets
from skein.registry.settings import resolve_tracing_service
from skein.sdk.tracers import load_tracer
from skein.services.tracing import Tracing
from skein.storage.mirror import MirroredStore

SCHEME = re.compile(r"^[A-Za-z][\w+.-]*:/+")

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


def tracer_problems(
    tracing: Tracing, environ: Mapping[str, str], root: Path, more_secrets: Sequence[str] = ()
) -> tuple[list[str], str]:
    """What the method `problems` of the tracer says about its settings, and why it could not
    be asked, masked and one line each. It is not asked while the settings have a problem that
    is not a secret without a value."""
    found = tracing.resolved
    if not tracing.use or set(found.problems) - set(found.missing_secrets):
        return [], ""
    tracer, _ = load_tracer(tracing.use)
    # Static: a property of the tracer is its own code, which this process does not run.
    if tracer is None or getattr_static(tracer, "problems", None) is None:
        return [], ""
    settings = with_secrets(found.values, found.secret_env, environ)
    secrets = [*more_secrets, *tracing.secrets(environ), *_in_addresses(settings)]
    texts, unchecked = check_settings(tracing.use, settings, secrets, environ, root)
    mask = Masker(secrets).mask

    def line(text: str) -> str:
        return " ".join(mask(text).encode(errors="replace").decode().split())

    if unchecked:
        unchecked = f"its settings could not be checked: {unchecked}"
    return [line(text) for text in texts], unchecked


def _in_addresses(value: Any) -> Iterator[str]:
    """What can be a password or a token in the addresses of the settings: all before the last
    `@`, the query and the fragment. An address can be written wrong."""
    if isinstance(value, Mapping):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _in_addresses(item)
    elif isinstance(value, str):
        before = SCHEME.sub("", value.rpartition("@")[0])
        tails = [value.partition("?")[2], value.partition("#")[2]]
        values = [part for tail in tails for part in re.split("[&=?#]", tail)]
        for part in (before, before.partition(":")[2], *tails, *values):
            yield from (part, unquote(part))


def check_tracing(sk: Project) -> tuple[list[Problem], list[Problem]]:
    """What the tracer says about its settings, as problems at `[tracing]` (`skein check`), and
    a warning when it could not be asked."""
    environment = sk.environment
    tracing = resolve_tracing_service(sk.registry, environment, sk.settings)
    texts, unchecked = tracer_problems(tracing, environment, sk.registry.root)
    if not texts and not unchecked:
        return [], []
    toml = sk.registry.root / "skein.toml"
    written = toml.read_text(encoding="utf-8")
    header = re.search(r"^[ \t]*\[[ \t]*tracing[ \t]*[\].]", written, re.MULTILINE)
    line = written.count("\n", 0, header.start()) + 1 if header else 1
    hint = "Correct [tracing] in skein.toml or the settings of the tracer."

    def at(text: str) -> Problem:
        return Problem("C002", _said(tracing, text), Location(str(toml), line), hint)

    return [at(text) for text in texts], [at(unchecked)] if unchecked else []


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
    texts, unchecked = tracer_problems(tracing, environment, registry.root, secret_values)
    if unchecked:
        texts = [unchecked]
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
