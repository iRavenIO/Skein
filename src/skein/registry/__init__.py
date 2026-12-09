"""Find and load steps, drivers, kinds and executors."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from skein.env.config import ProjectConfig
from skein.model.definitions import DriverDef
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.protocols import Executor
from skein.model.settings import SettingDef
from skein.registry.bindings import driver_contract, resolve_driver
from skein.registry.catalog import catalog
from skein.registry.discover import (
    load_driver_contracts,
    load_executors,
    load_kinds,
    load_step_source,
)
from skein.registry.sources import StepSources
from skein.sdk.driver import Driver


class Registry:
    def __init__(self, config: ProjectConfig, root: str | Path) -> None:
        self.config, self.root = config, Path(root).resolve()
        self.problems = list(config.problems)
        self.kinds = load_kinds()
        # Contracts of installed driver packages (skein.drivers); `contracts` holds the bound ones.
        self.installed = load_driver_contracts(self.problems)
        self.executor_types = load_executors()
        self.executors: dict[str, Executor] = {}
        for name, instance in config.executors.items():
            if instance.type == "inline":
                self.problem(
                    f"executor {name!r}: the inline executor is for tests; it cannot be configured"
                )
            elif instance.type not in self.executor_types:
                self.problem(f"unknown executor type {instance.type!r}")
            else:
                self.executors[name] = self.executor_types[instance.type](config=instance)
        self.sources = StepSources(
            [
                (entry, load_step_source(entry, self.root, self.problems))
                for entry in config.step_sources
            ]
        )
        known = {step.name for step in self.sources.all()}
        for unknown in config.step_overrides.keys() - known:
            self.problem(f"override names an unknown step {unknown!r}")
        for _, steps in self.sources.sources:
            for index, step in enumerate(steps):
                override = config.step_overrides.get(step.name)
                if override is not None:
                    changes: dict[str, Any] = {}
                    for field, value in (
                        ("needs", override.needs),
                        ("default_needs", override.default_needs),
                        ("timeout_s", override.timeout),
                        ("retry", override.retry),
                    ):
                        if value is not None:
                            changes[field] = value
                    steps[index] = replace(step, **changes)
        self.bindings: dict[str, Any] = {}
        self.contracts: dict[str, DriverDef] = {}
        # The settings schema of each binding (none for a fake): see registry/settings.py.
        self.settings: dict[str, tuple[SettingDef, ...]] = {}
        for name, binding in config.drivers.items():
            try:
                self.contracts[name] = driver_contract(binding, self.root).contract()
                self.bindings[name] = resolve_driver(binding, self.root)
                if not binding.use.startswith("fake:"):
                    implementation = self.bindings[name]
                    assert isinstance(implementation, type) and issubclass(implementation, Driver)
                    self.settings[name] = implementation.settings()
            except Exception as error:
                self.problem(f"cannot bind driver {name}: {error}")

    def problem(self, message: str) -> None:
        self.problems.append(
            Problem(
                "R005",
                message,
                Location(str(self.root / "skein.toml"), 1),
                "Correct the project configuration or installed packages.",
            )
        )

    def keyword_table(self) -> dict[str, str]:
        table: dict[str, str] = {}
        for name, kind in self.kinds.items():
            for keyword in kind.keywords:
                if keyword in table:
                    self.problem(f"keyword {keyword!r} belongs to more than one kind")
                table[keyword] = name
        return table

    def catalog(self) -> list[dict[str, Any]]:
        return catalog(self.sources, self.contracts)
