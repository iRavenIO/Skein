"""`skein config <binding> --probe`: try the ways a driver can be used (docs/17 · Probe)."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import traceback
from typing import TYPE_CHECKING

from skein.env.masking import Masker
from skein.look.screen import emit
from skein.registry.settings import resolve_binding
from skein.registry.variables import secret_variables
from skein.sdk.driver import Driver, DriverStore, ProbeRow
from skein.sdk.settings import Settings, build_settings
from skein.worker.context import Metrics

if TYPE_CHECKING:
    from skein.api.planning import Planning


def probe(project: Planning, address: str) -> list[ProbeRow]:
    """The rows of the driver's own `probe`, which calls the real service. Raises
    `ValueError` when the binding cannot be probed; no text holds a secret."""
    name = address.removeprefix("drivers.")
    registry, environment = project.registry, project.environment
    if name not in registry.config.drivers:
        known = ", ".join(registry.config.drivers) or "none"
        raise ValueError(f"no driver binding named {address!r}; known: {known}")
    cls = registry.bindings.get(name)
    if not isinstance(cls, type) or not issubclass(cls, Driver):
        raise ValueError(f"drivers.{name} is not bound to an implementation")
    if cls.probe is Driver.probe:
        raise ValueError(f"drivers.{name}: {cls.__name__} has no probe")
    found = resolve_binding(registry, name, environment, project.settings)
    if found.problems:
        raise ValueError("; ".join(problem.message for problem in found.problems))
    secrets = {path: environment[variable] for path, variable in found.secret_env.items()}
    contract, env_map = registry.contracts.get(name), registry.config.drivers[name].env_map
    held = secret_variables(found, contract.env if contract is not None else ())
    held += [env_map[variable] for variable in held if variable in env_map]
    # The driver reads `os.environ`, which can differ from the environment of the project.
    masker = Masker(
        source[variable]
        for source in (environment, os.environ)
        for variable in held
        if variable in source
    )
    mask = masker.mask
    said = io.StringIO()  # what the driver prints and logs, shown masked on standard error
    with tempfile.TemporaryDirectory() as folder:
        try:
            driver = cls(**registry.config.drivers[name].options)
            config = getattr(cls, "Config", None)
            if isinstance(config, type) and issubclass(config, Settings):
                driver.config = build_settings(config, found.values, secrets)
            driver.store, driver.metrics = DriverStore(folder, mask), Metrics()
            driver.hide_with(masker.add)
            driver.job_excerpt = masker.excerpt
            driver.project_root, driver.log = registry.root, _ProbeLog(said)
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                rows = driver.probe()
        except Exception as error:
            text = mask(f"{type(error).__name__}: {error}")
            raise ValueError(f"drivers.{name}: the probe failed: {text}") from None
        finally:
            emit(mask(said.getvalue()), end="", file=sys.stderr)
    return [
        ProbeRow(mask(row.name), row.works, row.seconds, mask(row.error_kind), mask(row.detail))
        for row in rows
    ]


class _ProbeLog:
    """The driver's `self.log` during a probe: one line of text for each record."""

    def __init__(self, stream: io.StringIO, bound: dict[str, object] | None = None) -> None:
        self.stream, self.bound = stream, bound or {}

    def _add(
        self, level: str, message: str, args: tuple[object, ...], fields: dict[str, object]
    ) -> None:
        text = message % args if args else message
        more = "".join(f" {name}={value}" for name, value in {**self.bound, **fields}.items())
        self.stream.write(f"{level}: {text}{more}\n")

    def debug(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("debug", message, args, fields)

    def info(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("info", message, args, fields)

    def warning(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("warning", message, args, fields)

    def error(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("error", message, args, fields)

    def exception(self, message: str, /, *args: object, **fields: object) -> None:
        self._add("error", message, args, fields)
        self.stream.write(traceback.format_exc())

    def bind(self, **fields: object) -> _ProbeLog:
        return _ProbeLog(self.stream, {**self.bound, **fields})
