"""Service: something that runs beside a run, such as a model server (docs/17 · Services of a
run)."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any, Protocol

from skein.sdk.loading import load_symbol
from skein.sdk.settings import Settings, build_settings

METHODS = ("serve", "ready", "binding")


class Service(Protocol):
    """What `[services.<name>] use = "module:Class"` names.

    The class is made without arguments. Then `self.config` is set, an instance of `Config`;
    `contract` and `port` are read after that, so they may follow from the settings."""

    Config: type  # its settings, a `Settings` class as in a driver
    contract: str  # the driver contract its address serves, e.g. "forecast"
    port: int  # where it listens

    def serve(self) -> None:
        """Do the work. Runs until the job is stopped: returning is the end of the service."""
        ...

    def ready(self) -> bool:
        """Whether it answers. Asked again and again, beside `serve`."""
        ...

    def binding(self, address: str) -> dict[str, Any]:
        """The driver that talks to it at `<host>:<port>`: `{"use": "module:Class",
        "settings": {…}}`. The settings hold no secret."""
        ...


def load_service(use: str, root: str | Path) -> type:
    """The class. Raises an error that says what is wrong with it."""
    found = load_symbol(use, root)
    if not isinstance(found, type):
        raise TypeError(f"{use} is not a class")
    for method in METHODS:
        if not callable(getattr(found, method, None)):
            raise TypeError(f"{use} is not a Service: it has no {method}()")
    if settings_of(found) is None and getattr(found, "Config", None) is not None:
        raise TypeError(f"{use}.Config is not a Settings class")
    return found


def settings_of(cls: type) -> type[Settings] | None:
    config = getattr(cls, "Config", None)
    return config if isinstance(config, type) and issubclass(config, Settings) else None


def make_service(
    cls: type,
    values: Mapping[str, Any],
    secrets: Mapping[str, str] | None = None,
    without: Collection[str] = (),
) -> Service:
    """A service with its settings. Reading a secret in `without` raises `NoValue`."""
    service: Any = cls()
    config = settings_of(cls)
    service.config = (
        build_settings(config, dict(values), dict(secrets or {}), without=without)
        if config is not None
        else None
    )
    made: Service = service
    return made
