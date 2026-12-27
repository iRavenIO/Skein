"""The interface of a remote run store (docs/18 · Store packages)."""

from __future__ import annotations

import builtins
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


class StoreError(OSError):
    """The store cannot be reached, or refused a request."""


@runtime_checkable
class RemoteRoot(Protocol):
    """An opened store. Keys are relative to the URL's prefix, with `/` between their parts. The
    core owns the order of writes and the local folder; a root only moves bytes. A request that
    fails raises `StoreError`."""

    conditional: bool  # whether put(..., if_absent=True) is atomic

    def get(self, key: str) -> bytes:
        """The object. `KeyError` when there is none."""
        ...

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        """Write the object. False, and nothing written, when `if_absent` and it exists."""
        ...

    def list(self, prefix: str) -> builtins.list[str]:
        """The keys that start with this text, in order."""
        ...

    def delete(self, key: str) -> None:
        """Remove the object. No error when there is none."""
        ...

    def download(self, key: str, to: Path) -> None:
        """Write the object to a local file, without holding it in memory. `KeyError` when there
        is none."""
        ...

    def upload(self, path: Path, key: str) -> None:
        """Write a local file as an object, without holding it in memory."""
        ...


@runtime_checkable
class RemoteStore(Protocol):
    """The plugin of one URL scheme."""

    scheme: str

    def open(self, url: str, settings: Mapping[str, Any]) -> RemoteRoot:
        """The store at this URL. `settings` are those of the driver binding that the project
        names for the store, secrets included."""
        ...
