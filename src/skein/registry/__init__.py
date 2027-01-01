"""Find and load steps, drivers, kinds and executors."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from skein.builtin.otherwise import LineIsDoneAgain, LineIsSkipped
from skein.builtin.pick import Pick
from skein.builtin.start import Every, EveryDay
from skein.env.config import ProjectConfig
from skein.model.definitions import DriverDef
from skein.model.feature import Location
from skein.model.origin import Origin
from skein.model.plan import Problem
from skein.model.protocols import Executor
from skein.model.settings import SettingDef, with_call_settings
from skein.registry.bindings import driver_contract, resolve_driver
from skein.registry.catalog import catalog
from skein.registry.discover import (
    is_folder,
    load_driver_contracts,
    load_executors,
    load_kinds,
    load_step_source,
)
from skein.registry.services import load_services
from skein.registry.sources import StepSources
from skein.sdk.driver import Driver

# The steps of the core that a line can name.
BUILT_IN = (Pick, Every, EveryDay, LineIsSkipped, LineIsDoneAgain)


class Registry:
    def __init__(
        self, config: ProjectConfig, root: str | Path, origin: Origin | None = None
    ) -> None:
        self.config, self.root = config, Path(os.path.abspath(root))
        self.origin = origin  # of the run that goes on here, when it started elsewhere
        self.globs: dict[str, list[str]] = {}  # what the patterns of the last plan stood for
        self.problems = list(config.problems)
        self.kinds = load_kinds()
        # Contracts of installed driver packages (skein.drivers); `contracts` holds the bound ones.
        self.installed = load_driver_contracts(self.problems)
        self.executor_types = load_executors(self.problems)
        self.executors: dict[str, Executor] = {}
        for name, instance in config.executors.items():
            if instance.type == "inline":
                self.problem(
                    f"executor {name!r}: the inline executor is for tests; it cannot be configured"
                )
            elif instance.type not in self.executor_types:
                self.problem(f"unknown executor type {instance.type!r}")
            else:
                try:
                    self.executors[name] = self.executor_types[instance.type](config=instance)
                except Exception as error:  # an option that the type refuses
                    self.problem(f"executors.{name}: {error}")
        known_as = origin.project if origin is not None else None
        self.sources = StepSources(
            [
                (entry, load_step_source(entry, self.root, self.problems, known_as))
                for entry in config.step_sources
            ]
            + [
                ("skein", [step.to_def() for step in BUILT_IN])
            ],  # last: a step of the project goes first
            frozenset(e for e in config.step_sources if not is_folder(e, self.root)),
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
        # The classes of driver objects that replace a binding, as in a test.
        self.objects: dict[str, type[Driver]] = {}
        # The settings schema of each binding (none for a fake): see registry/settings.py.
        self.settings: dict[str, tuple[SettingDef, ...]] = {}
        # Bindings a fake or an object with its own config replaces: never resolved.
        for scheme, name in config.sources.items():
            if name not in config.drivers:
                self.problem(f"sources.{scheme} names an unknown driver binding {name!r}")
        self.replaced = {name for name, binding in config.drivers.items() if binding.replaced}
        for name, binding in config.drivers.items():
            try:
                self.contracts[name] = driver_contract(binding, self.root).contract()
                self.bindings[name] = resolve_driver(binding, self.root)
                if not binding.use.startswith("fake:"):
                    implementation = self.bindings[name]
                    assert isinstance(implementation, type) and issubclass(implementation, Driver)
                    self.settings[name] = with_call_settings(implementation.settings())
                    # With what the implementation says for `skein uses`; the rest is equal.
                    self.contracts[name] = implementation.contract()
            except Exception as error:
                self.problem(f"cannot bind driver {name}: {error}")
        self.services = load_services(config.services, self.root, self.problem)

    @property
    def known_contracts(self) -> dict[str, DriverDef]:
        """The contract of each driver name: that of the project's binding, else that of an
        installed driver package."""
        return {**self.installed, **self.contracts}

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
