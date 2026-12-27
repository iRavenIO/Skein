"""A source plugin for `mem://` URIs, registered through fake entry points."""

from __future__ import annotations

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest


class MemSource:
    scheme = "mem"

    def __init__(self, objects: dict[str, str]) -> None:
        self.objects = objects  # URI -> fingerprint
        self.calls: list[tuple[str, str]] = []
        self.settings: Mapping[str, Any] = {}

    def exists(self, uri: str, settings: Mapping[str, Any]) -> bool:
        self.calls.append(("exists", uri))
        self.settings = settings
        return uri in self.objects

    def fingerprint(self, uri: str, settings: Mapping[str, Any]) -> str:
        self.calls.append(("fingerprint", uri))
        return self.objects[uri]


def register(monkeypatch: pytest.MonkeyPatch, *plugins: Any, name: str = "mem") -> None:
    """Make `plugins` the entry points of `skein.sources` with this name. An exception stands
    for a plugin that fails to load."""

    def loader(plugin: Any) -> Any:
        def load() -> Any:
            if isinstance(plugin, Exception):
                raise plugin
            return plugin

        return load

    entries = [
        SimpleNamespace(name=name, dist=SimpleNamespace(name=f"package-{i}"), load=loader(plugin))
        for i, plugin in enumerate(plugins)
    ]
    monkeypatch.setattr("skein.registry.remote.entry_points", lambda group: entries)
