"""The base of `Skein`: how a project is opened, and what every part of the API needs."""

from __future__ import annotations

import copy
import dataclasses
import os
from collections.abc import Container, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from skein.api.fetching import flow_of, run_states
from skein.api.flow_secrets import declared_secrets
from skein.api.naming import now_at
from skein.api.stores import Inside, Stores
from skein.env.config import DriverBinding, ExecutorInstance, load_config
from skein.env.masking import Masker
from skein.env.resolve import ResolvedEnv, resolve_env
from skein.env.settings import Resolved
from skein.executors.base import BaseExecutor
from skein.executors.inline import InlineExecutor
from skein.executors.local import LocalExecutor
from skein.model.origin import Origin
from skein.model.plan import Plan, Problem
from skein.model.protocols import Executor
from skein.model.settings import with_call_settings
from skein.registry import Registry
from skein.registry.bindings import replace_use
from skein.registry.project import ProjectSettings, has_schema, project_settings
from skein.registry.services import replacement
from skein.registry.settings import (
    resolve_bindings,
    used_bindings,
)
from skein.sdk.driver import Driver


@dataclass
class Project(Stores):
    """An open project: its configuration, its registry and its environment."""

    root: str | Path = "."
    # The file given with --env; relative to the current directory.
    env_file: str | Path | None = None
    # Where run folders go; replaces the [store] url when given.
    runs: str | Path | None = None
    # Driver name -> `use` value, from --driver; replaces the binding in skein.toml.
    drivers: Mapping[str, str] | None = None
    # --wait block | exit; the [skein] wait setting when not given.
    wait: str | None = None
    # Setting values given as if they were in YAML files: `drivers.<binding>.<field>`.
    settings: Mapping[str, Any] | None = None
    # Where the run that goes on here started, and the job in which this engine works.
    origin: Origin | None = None
    inside: Inside | None = None
    registry: Registry = field(init=False)
    project_settings: ProjectSettings | None = field(init=False)

    def __post_init__(self) -> None:
        self.root = Path(os.path.abspath(self.root))  # as given: links are not followed
        self.config = load_config(self.root)
        if self.drivers:
            bindings = dict(self.config.drivers)
            for name, use in self.drivers.items():
                if name in self.config.services:  # it does not start; this driver answers
                    bindings[name] = replacement(
                        self.config, name, use, self.root, self.environment, self.settings
                    )
                    continue
                if name not in bindings:
                    raise ValueError(f"--driver names an unknown driver {name!r}")
                bindings[name] = replace_use(bindings[name], use)
            self.config = dataclasses.replace(self.config, drivers=bindings)
        # With a schema the values of `[config]` are typed; the lines read them as before.
        self.project_settings = None
        if has_schema(self.root, self.config.config_dir):
            self.project_settings = project_settings(
                self.root,
                self.config.config_dir,
                self.config.config,
                self.environment,
                self.settings,
            )
        if self.project_settings is not None:
            self.config = dataclasses.replace(self.config, config=self.project_settings.values)
        self.registry = Registry(self.config, self.root, self.origin)
        if self.project_settings is not None:
            self.registry.problems += self.project_settings.problems
        self._mask_problems()

    def _mask_problems(self) -> None:
        """A problem may hold the text of an error that the code of a driver, a service or
        a step raised while it was imported."""
        problems = self.registry.problems
        if not problems:
            return
        try:
            environ: Mapping[str, str] = self.environment
        except (OSError, ValueError):  # the env file cannot be read; a command says so later
            environ = os.environ
        settings, project = self.settings, self.project_settings
        mask = Masker(declared_secrets(self.registry, environ, settings, project)).mask
        problems[:] = [dataclasses.replace(one, message=mask(one.message)) for one in problems]

    def copy_of(self, data: Mapping[str, Any]) -> Self:
        """This project as the one in which the run of this `run.json` started: itself, or with
        the names of the first when that has another folder."""
        origin = Origin.of(data)
        if origin is None or origin.project == str(Path(self.root).resolve()):
            return self
        if self.origin is not None and self.origin.project == origin.project:
            return self
        return dataclasses.replace(self, origin=origin)

    @property
    def problems(self) -> list[Problem]:
        """Problems of the project itself: its configuration and its step sources."""
        return list(self.registry.problems)

    @property
    def environment(self) -> ResolvedEnv:
        return resolve_env(os.environ, self.env_file, self.config.env_defaults)

    def _driver_settings(
        self, built: Plan, registry: Registry, lines: Container[int] | None = None
    ) -> dict[str, Resolved]:
        """The settings of the drivers these lines use, or of every line."""
        names = used_bindings(built, lines)
        return resolve_bindings(registry, names, self.environment, self.settings)

    def _executors(
        self, executor: Executor | str | None, driver_objects: Mapping[str, Driver] | None
    ) -> dict[str, Executor]:
        """The executor of each instance, with the environment of this project."""
        found = self._chosen(executor, driver_objects)
        for instance in found.values():
            if isinstance(instance, BaseExecutor):
                instance.environment = self.environment
        return found

    def _chosen(
        self, executor: Executor | str | None, driver_objects: Mapping[str, Driver] | None
    ) -> dict[str, Executor]:
        if executor is None and driver_objects is None:
            found = dict(self.registry.executors)
            if self.inside is not None:
                name = self.inside.beside
                found[name] = LocalExecutor(ExecutorInstance(name, LocalExecutor.type_name))
            return found
        chosen: Executor
        if executor is None or executor == "inline":
            chosen = InlineExecutor(dict(driver_objects or {}))
        elif isinstance(executor, str):
            if driver_objects is not None:
                raise ValueError("driver objects need the inline executor")
            if executor not in self.registry.executor_types:
                raise ValueError(f"unknown executor type {executor!r}")
            chosen = self.registry.executor_types[executor]()
        else:
            chosen = executor
        # One chosen executor replaces every configured one for this run.
        return {name: chosen for name in self.registry.executors}

    def _registry_with(self, objects: Mapping[str, Driver] | None) -> Registry:
        """The registry with driver objects in place of their skein.toml bindings."""
        if not objects:
            return self.registry
        drivers = dict(self.config.drivers)
        contracts = dict(self.registry.contracts)
        for name, driver in objects.items():
            if not isinstance(driver, Driver):
                raise TypeError(f"driver object {name!r} must be a Driver")
            definition = type(driver).contract()
            contracts[name] = definition
            old = drivers.get(name)
            drivers[name] = DriverBinding(
                f"{type(driver).__module__}:{type(driver).__qualname__}",
                old.env_map if old else {},
                {},
                definition.name,
            )
        registry = copy.copy(self.registry)
        registry.config = dataclasses.replace(self.config, drivers=drivers)
        registry.contracts = contracts
        registry.objects = {name: type(driver) for name, driver in objects.items()}
        registry.replaced = self.registry.replaced - objects.keys() | {
            name for name, driver in objects.items() if driver.scripted or driver.config is not None
        }
        # An object that has its config keeps it, and a fake has none; otherwise the schema
        # of its class applies.
        registry.settings = {
            **self.registry.settings,
            **{n: with_call_settings(type(driver).settings()) for n, driver in objects.items()},
        }
        return registry

    def input_values(self, inputs: Mapping[str, Any] | None = None) -> dict[str, Any]:
        environment = self.environment
        values = {
            name: environment[variable]
            for name, variable in self.config.inputs_env.items()
            if variable in environment
        }
        values.update(inputs or {})
        return values

    def list_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        """Every run in the run store, also of other computers, oldest first: id,
        flow, status, started, waiting for."""
        found = []
        for run_id, data in run_states(self):
            if status is not None and data.get("status") != status:
                continue
            waiting = data.get("waiting") or {}
            found.append(
                {
                    "id": data.get("id", run_id),
                    "feature": data.get("feature"),
                    "status": data.get("status"),
                    "started": data.get("started"),
                    "waiting_for": waiting.get("text"),
                    "deadline": waiting.get("deadline"),
                }
            )
        return found

    def runs_of(self, feature: str | Path, status: str | None = None) -> list[dict[str, Any]]:
        """The runs of one flow file, oldest first, as `list_runs` gives them."""
        root = Path(self.root)
        wanted = (root / feature).resolve()
        ran = {
            run_id
            for run_id, data in run_states(self)
            if data.get("feature") and now_at(flow_of(self, data)).resolve() == wanted
        }
        return [run for run in self.list_runs(status) if run["id"] in ran]
