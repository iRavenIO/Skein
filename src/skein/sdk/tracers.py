"""Tracers: where the spans of a run go (docs/18 · Tracer packages). A package registers one in the
entry point group `skein.tracers`; the entry point's name is what `[tracing] use` names."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from importlib.metadata import entry_points
from typing import Any, Protocol, runtime_checkable

from skein.model.spans import SPAN_KINDS, Span
from skein.sdk.settings import Settings

__all__ = ["GROUP", "SPAN_KINDS", "Span", "SpansLost", "Tracer", "config_of", "load_tracer"]

GROUP = "skein.tracers"


class SpansLost(Exception):
    """The batch is done and must not come again; `count` of its spans were not taken."""

    def __init__(self, reason: str, count: int) -> None:
        if count < 0:
            raise ValueError(f"the count of lost spans is {count}")
        super().__init__(reason)
        self.reason, self.count = reason, count


@runtime_checkable
class Tracer(Protocol):
    """Gets the spans of a run in a process of its own, beside the engine. A class may have a
    `Config`, a `Settings` class as in a driver, and a method `problems(settings)` that gives a
    list of texts: why it cannot work with these settings."""

    name: str

    def export(self, spans: Sequence[Span], settings: Mapping[str, Any]) -> None:
        """Send these spans. An exception means that none of them counts as sent: the same spans
        come again, so a span can arrive twice. Only `SpansLost` means that the batch is done,
        without some of its spans. `settings` are the values of `Config`, secrets
        too, and `run_dir`, the folder of the run on this machine."""
        ...


def load_tracer(name: str) -> tuple[Tracer | None, str]:
    """The installed tracer of that name, or None and why there is none."""
    entries = list(entry_points(group=GROUP))
    found = [entry for entry in entries if entry.name == name]
    if not found:
        known = ", ".join(sorted({entry.name for entry in entries})) or "none"
        return None, f"no installed package registers the tracer {name!r}; there is: {known}"
    if len(found) > 1:
        return None, f"two or more packages register the tracer {name!r}"
    try:
        loaded = found[0].load()
        tracer = loaded() if isinstance(loaded, type) else loaded
        config_of(tracer)
    except Exception as error:
        return None, f"the tracer {name!r} cannot be loaded: {type(error).__name__}: {error}"
    if not isinstance(tracer, Tracer):
        return None, f"the tracer {name!r} has no name and export"
    return tracer, ""


def config_of(tracer: object) -> type[Settings] | None:
    """The settings class of a tracer."""
    config = getattr(tracer, "Config", None)
    if config is None:
        return None
    if not (isinstance(config, type) and issubclass(config, Settings)):
        raise TypeError("its Config is not a Settings class")
    return config
