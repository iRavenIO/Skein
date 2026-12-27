"""Where jobs run and where their files are kept: the tables `[executors]` and `[store]` of
`skein.toml` (docs/16)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from skein.env.config import _Loader

ACCESS = ("direct", "sync")
PROJECT = ("mounted", "image", "snapshot")
DEFAULT_STORE = "file://.runs"
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class ExecutorInstance:
    name: str
    type: str
    offers: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    tag_settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    store: str = "direct"  # how its workers reach the run store: direct or sync
    project: str = "mounted"  # how they get the project: mounted, image or snapshot
    # Variable -> where its value comes from, in the words of the executor type.
    secrets: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class StoreTable:
    url: str = DEFAULT_STORE
    cache: str = ".runs"  # the local side of a store that is no folder
    binding: str | None = None  # the driver binding whose settings the store gets


def store_schemes() -> set[str]:
    """The schemes of `[store] url` that can be used. No plugin is loaded for this."""
    return {"file", *(entry.name for entry in entry_points(group="skein.stores"))}


def read_store(loader: _Loader, table: dict[str, Any]) -> StoreTable:
    loader.known(table, "store", "url cache binding")
    url = loader.string(table.get("url", DEFAULT_STORE), "store.url", DEFAULT_STORE)
    scheme = url.partition("://")[0].lower()
    if not all(url.partition("://")):
        loader.problem("store.url", f'must be an address such as "{DEFAULT_STORE}"')
    elif scheme not in store_schemes():
        message = f"no installed package offers {scheme}:// stores"
        loader.problem("store.url", f"{message}; one is skein-stores-{scheme}")
    cache = loader.string(table.get("cache", ".runs"), "store.cache", ".runs")
    if not cache.strip():
        loader.problem("store.cache", "must name a folder")
        cache = ".runs"
    binding = table.get("binding")
    if binding is not None:
        binding = loader.string(binding, "store.binding") or None
    return StoreTable(url, cache, binding)


def read_executors(
    loader: _Loader, table: dict[str, Any], store_url: str
) -> dict[str, ExecutorInstance]:
    found = {}
    for name, value in table.items():
        if name == "order":
            continue
        key = f"executors.{name}"
        instance = loader.table(value, key)
        loader.known(instance, key, "type offers options tags store project secrets")
        access = _one_of(loader, instance.get("store", ACCESS[0]), f"{key}.store", ACCESS)
        # A worker without a shared folder cannot see the project folder either.
        usual = "snapshot" if access == "sync" else "mounted"
        project = _one_of(loader, instance.get("project", usual), f"{key}.project", PROJECT)
        if access == "sync" and store_url.startswith("file://"):
            loader.problem(
                f"{key}.store", '"sync" needs a [store] url that is no folder: workers reach it'
            )
        if access == "sync" and project == "mounted":
            loader.problem(
                f"{key}.project",
                '"mounted" needs store = "direct": a worker with "sync" shares no folder; '
                'write "snapshot" or "image"',
            )
        if access == "direct" and project == "snapshot":
            loader.problem(f"{key}.project", '"snapshot" needs store = "sync" to fetch it')
        found[name] = ExecutorInstance(
            name,
            loader.string(instance.get("type", name), f"{key}.type"),
            loader.strings(instance.get("offers", []), f"{key}.offers"),
            loader.table(instance.get("options", {}), f"{key}.options"),
            {
                tag: loader.table(settings, f"{key}.tags.{tag}")
                for tag, settings in loader.table(instance.get("tags", {}), f"{key}.tags").items()
            },
            access,
            project,
            _secrets(loader, instance.get("secrets", {}), f"{key}.secrets"),
        )
    return found


def _one_of(loader: _Loader, value: Any, key: str, allowed: tuple[str, ...]) -> str:
    if value in allowed:
        return str(value)
    loader.problem(key, "must be " + " or ".join(f'"{name}"' for name in allowed))
    return allowed[0]


def _secrets(loader: _Loader, value: Any, key: str) -> dict[str, str]:
    found = loader.mapping(value, key)
    for name, where in list(found.items()):
        if not _VARIABLE.fullmatch(name):
            loader.problem(f"{key}.{name}", "is no name of an environment variable")
        elif not where.strip():
            loader.problem(f"{key}.{name}", "must say where the value comes from")
    return found
