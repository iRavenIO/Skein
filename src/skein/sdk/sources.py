"""Source plugins: how Core knows an object on remote storage without reading it (docs/19 ·
Remote storage). A package registers one per URI scheme in the entry point group
`skein.sources`; the entry point's name is the scheme."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

GROUP = "skein.sources"


@runtime_checkable
class Source(Protocol):
    """The plugin of one scheme. `settings` are those of the driver binding the project names
    for the scheme, secrets included. Both methods are called at most once per run and URI."""

    scheme: str

    def exists(self, uri: str, settings: Mapping[str, Any]) -> bool:
        """Whether the object is there and can be read."""
        ...

    def fingerprint(self, uri: str, settings: Mapping[str, Any]) -> str:
        """A text that changes when the object's content changes, such as its version id."""
        ...
