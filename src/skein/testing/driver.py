"""driver_for_test: build a driver implementation outside a run, with its services set."""

from __future__ import annotations

import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypeVar

from skein.env.settings import resolve
from skein.sdk.driver import Driver, DriverStore
from skein.sdk.settings import Settings, build_settings
from skein.worker.context import Metrics


class CollectedLog:
    """A driver's `self.log` in a unit test: every record is kept in `records`."""

    def __init__(
        self,
        binding: str,
        records: list[dict[str, Any]] | None = None,
        bound: Mapping[str, Any] | None = None,
    ) -> None:
        self.binding = binding
        self.records: list[dict[str, Any]] = records if records is not None else []
        self.bound = dict(bound or {})

    def _add(
        self, level: str, message: str, args: tuple[object, ...], fields: dict[str, Any]
    ) -> None:
        text = message % args if args else message
        self.records.append(
            {
                "level": level,
                "message": text,
                "source": "driver",
                "driver": self.binding,
                "fields": {**self.bound, **fields},
            }
        )

    def debug(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("debug", message, args, fields)

    def info(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("info", message, args, fields)

    def warning(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("warning", message, args, fields)

    def error(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("error", message, args, fields)

    def exception(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("error", message, args, {**fields, "traceback": traceback.format_exc()})

    def bind(self, **fields: object) -> CollectedLog:
        return CollectedLog(self.binding, self.records, {**self.bound, **fields})


def _flatten(values: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, value in values.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            found.update(_flatten(value, name + "."))
        else:
            found[name] = value
    return found


def _binding_name(cls: type[Driver]) -> str:
    """The name of the contract (the class that subclasses `Driver`), lower case: `Files` is
    `files`. Settings of a driver are read at `drivers.<this name>`."""
    contract = next((base for base in cls.__mro__ if Driver in base.__bases__), cls)
    return contract.__name__.lower()


D = TypeVar("D", bound=Driver)


def driver_for_test(
    cls: type[D],
    root: str | Path,
    settings: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    **options: Any,
) -> D:
    """An instance of `cls` as the worker would give it to a step.

    `config` is resolved from `settings` (the YAML layer: field names, dotted or nested),
    `environ` and the defaults; a problem raises `ValueError`. `log` collects records in
    `driver.log.records`, `metrics` is a fresh `Metrics`, `store` lives under `root/.state` and
    `project_root` is `root`. `options` go to the constructor."""
    folder = Path(root)
    binding = _binding_name(cls)
    driver = cls(**options)
    config = getattr(cls, "Config", None)
    if isinstance(config, type) and issubclass(config, Settings):
        address = f"drivers.{binding}"
        given = {f"{address}.{key}": value for key, value in _flatten(settings or {}).items()}
        variables = environ or {}
        resolved = resolve(cls.settings(), address, folder / "config", variables, given)
        if resolved.problems:
            raise ValueError(
                "; ".join(
                    f"{p.message}. {p.hint}" if p.hint else p.message for p in resolved.problems
                )
            )
        secrets = {path: variables[name] for path, name in resolved.secret_env.items()}
        driver.config = build_settings(config, resolved.values, secrets)
    driver.log = CollectedLog(binding)
    driver.metrics = Metrics()
    driver.store = DriverStore(folder / ".state")
    driver.project_root = folder
    return driver
