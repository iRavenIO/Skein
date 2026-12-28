"""The store of a plugin as the core uses it, in the engine and in a worker: what it raises has a
text without the secrets."""

from __future__ import annotations

import builtins
import traceback
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

from skein.model.stores import RemoteRoot, RemoteStore, StoreError


def open_guarded(
    plugin: RemoteStore, url: str, settings: Mapping[str, Any], mask: Callable[[str], str]
) -> RemoteRoot:
    """The opened store of this URL. `StoreError` when the plugin fails, also for every later
    request."""
    try:
        root = plugin.open(url, settings)
    except Exception as error:
        failed = _failed(error, mask, f"{url} cannot be opened: ")
        if failed is error:
            raise
        raise failed from error
    return _Root(root, mask)


def _failed(error: Exception, mask: Callable[[str], str], what: str = "") -> StoreError:
    """What a plugin raised, as the `StoreError` to raise from it."""
    if isinstance(error, StoreError):
        return error if mask(str(error)) == str(error) else StoreError(mask(str(error)))
    place = traceback.extract_tb(error.__traceback__)[-1]
    said = f"{type(error).__name__}: {mask(str(error))} (at {place.filename}:{place.lineno})"
    return StoreError(what + said)


class _Root:
    """The store of a plugin, whose requests raise nothing but `StoreError`, and `KeyError`
    for an object that is not there. Whatever else the plugin has is passed on too."""

    def __init__(self, root: RemoteRoot, mask: Callable[[str], str]) -> None:
        self._root, self._mask = root, mask

    @property
    def conditional(self) -> bool:
        return self._root.conditional

    @conditional.setter
    def conditional(self, value: bool) -> None:
        self._root.conditional = value

    def _ask(self, request: Callable[..., Any], *args: Any, **named: Any) -> Any:
        try:
            return request(*args, **named)
        except Exception as error:
            failed = _failed(error, self._mask)
            if failed is error:
                raise
            raise failed from error

    def _fetch(self, request: Callable[..., Any], *args: Any) -> Any:
        """`get` and `download`: `KeyError` says that there is no object."""
        try:
            return request(*args)
        except KeyError:
            raise
        except Exception as error:
            failed = _failed(error, self._mask)
            if failed is error:
                raise
            raise failed from error

    def get(self, key: str) -> bytes:
        found: bytes = self._fetch(self._root.get, key)
        return found

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        written: bool = self._ask(self._root.put, key, data, if_absent=if_absent)
        return written

    def list(self, prefix: str) -> builtins.list[str]:
        keys: builtins.list[str] = self._ask(self._root.list, prefix)
        return keys

    def delete(self, key: str) -> None:
        self._ask(self._root.delete, key)

    def download(self, key: str, to: Path) -> None:
        self._fetch(self._root.download, key, to)

    def upload(self, path: Path, key: str) -> None:
        self._ask(self._root.upload, path, key)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        found = getattr(self._root, name)
        return partial(self._ask, found) if callable(found) else found
