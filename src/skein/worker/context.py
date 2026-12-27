"""The ctx object given to a step."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from skein.model.job import StepJob
from skein.model.result import LineFailure
from skein.sdk.driver import Driver
from skein.worker.log import StepLog


class CapabilityProxy:
    def __init__(self, driver: Driver, capabilities: list[str], step: str) -> None:
        self._driver = driver
        self._allowed = frozenset(capabilities)
        self._step = step

    @property
    def features(self) -> frozenset[str]:
        """The optional features the bound implementation offers (docs/08 · Features)."""
        return frozenset(getattr(self._driver, "features", frozenset()))

    def __getattr__(self, name: str) -> Any:
        if name not in self._allowed:
            raise AttributeError(f"step {self._step} did not declare capability {name}")
        method = getattr(self._driver, name)
        if not callable(method):
            raise AttributeError(f"driver capability {name} is not callable")
        return method


class Drivers:
    def __init__(self, drivers: dict[str, CapabilityProxy]) -> None:
        self._drivers = drivers

    def __contains__(self, name: str) -> bool:
        """Whether the project binds a driver of `optional_drivers` (docs/05 · Fields)."""
        return name in self._drivers

    def __getattr__(self, name: str) -> CapabilityProxy:
        if name not in self._drivers:
            raise AttributeError(f"step did not declare driver {name}, or no driver is bound to it")
        return self._drivers[name]


@dataclass
class Metrics:
    values: dict[str, float] = field(default_factory=dict)

    def add(self, name: str, number: float) -> None:
        if isinstance(number, bool) or not math.isfinite(number):
            raise ValueError("metrics must be finite numbers")
        self.values[name] = self.values.get(name, 0) + number


def freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value


class RunView:
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = freeze(data)

    def __getattr__(self, name: str) -> Any:
        if name not in self._data:
            raise AttributeError(name)
        return self._data[name]

    def __setattr__(self, name: str, value: Any) -> None:
        if "_data" in self.__dict__:
            raise AttributeError("the watcher run view is read-only")
        object.__setattr__(self, name, value)


class StepContext:
    def __init__(
        self,
        job: StepJob,
        drivers: dict[str, Driver],
        workdir: Path,
        log: StepLog,
        env: dict[str, str],
        run_view: dict[str, Any] | None = None,
    ) -> None:
        self.drivers = Drivers(
            {
                name: CapabilityProxy(driver, job.drivers[name]["capabilities"], job.step)
                for name, driver in drivers.items()
            }
        )
        self.log = log
        self.workdir = workdir
        self.metrics = Metrics()
        self.run_id, self.attempt, self.dry_run = job.run_id, job.attempt, job.dry_run
        self.idempotency_key = f"{job.run_id}:{job.execution}"
        # The hash of the key of ONCE: the same in every run that does the same thing.
        self.once_key: str | None = job.options.get("once", {}).get("hash")
        # Why the line above an OTHERWISE failed; None for the step of any other line.
        self.failure = LineFailure(**job.failure) if job.failure is not None else None
        self.env = MappingProxyType(env)
        if run_view is not None:
            self.run = RunView(run_view)
