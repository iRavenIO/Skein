"""Store plugins: a run store that is not a folder (docs/18 · Store packages). A package
registers one per URL scheme in the entry point group `skein.stores`; the entry point's name is
the scheme. `file` is built in and no plugin."""

from __future__ import annotations

import warnings
from importlib.metadata import entry_points

from skein.model.stores import RemoteRoot, RemoteStore, StoreError

__all__ = ["GROUP", "RemoteRoot", "RemoteStore", "StoreError", "load_store", "scheme_of"]

GROUP = "skein.stores"


def scheme_of(url: str) -> str:
    return url.split("://", 1)[0].lower() if "://" in url else ""


def load_store(scheme: str) -> tuple[RemoteStore | None, str]:
    """The plugin of a scheme, or None and why there is none. A plugin that cannot be used gives
    one warning."""
    found = [entry for entry in entry_points(group=GROUP) if entry.name == scheme]
    if not found:
        return None, "no installed package offers it"
    names = sorted(getattr(getattr(e, "dist", None), "name", None) or "a package" for e in found)
    if len(found) > 1:
        return None, _not_used(scheme, f"two or more packages register it: {', '.join(names)}")
    try:
        loaded = found[0].load()
        plugin = loaded() if isinstance(loaded, type) else loaded
    except Exception as error:
        return None, _not_used(scheme, f"{names[0]}: {type(error).__name__}: {error}")
    if not isinstance(plugin, RemoteStore):
        return None, _not_used(scheme, f"{names[0]}: it has no scheme and open")
    return plugin, ""


def _not_used(scheme: str, reason: str) -> str:
    warnings.warn(f"the store plugin {scheme!r} is not used: {reason}", stacklevel=3)
    return reason
