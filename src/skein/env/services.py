"""The services that a flow can ask for with `SERVE`: the tables `[services.<name>]` of
`skein.toml` (docs/17 · Services of a run)."""

from __future__ import annotations

import re
from collections.abc import Container
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from skein.env.config import _Loader

READY_TIMEOUT_S = 120.0
TAKEN = ("log", "tracing")  # the core's own services
OWN_KEYS = ("use", "requires", "ready_timeout")  # the rest of a table are the service's settings
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")  # what a slot `[name]` can hold


@dataclass(frozen=True)
class ServiceTable:
    name: str
    use: str  # "module:Class"
    requires: tuple[str, ...] = ()  # the tags that place its job
    ready_timeout_s: float = READY_TIMEOUT_S
    settings: dict[str, Any] = field(default_factory=dict)  # as they are written in the table
    written: frozenset[str] = frozenset()  # which of OWN_KEYS the table has


def read_services(
    loader: _Loader, table: dict[str, Any], drivers: Container[str]
) -> dict[str, ServiceTable]:
    found = {}
    for name, value in table.items():
        key = f"services.{name}"
        entry = loader.table(value, key)
        if name in TAKEN:
            loader.problem(
                key, f"{name} is a service of the core; its settings are in services/{name}.yaml"
            )
            continue
        if not _NAME.fullmatch(name):
            loader.problem(key, "a flow writes the name in [ ]: use letters, digits and _")
            continue
        if name in drivers:
            loader.problem(key, f"[drivers.{name}] has the same name, and WITH [{name}] needs one")
            continue
        use = loader.string(entry.get("use", ""), f"{key}.use")
        if ":" not in use:
            loader.problem(f"{key}.use", 'must name a class as "module:Class"')
            continue
        timeout = loader.duration(entry.get("ready_timeout", "120 s"), f"{key}.ready_timeout")
        found[name] = ServiceTable(
            name,
            use,
            loader.strings(entry.get("requires", []), f"{key}.requires"),
            READY_TIMEOUT_S if timeout is None else timeout,
            {k: v for k, v in entry.items() if k not in OWN_KEYS},
            frozenset(OWN_KEYS) & entry.keys(),
        )
    return found
