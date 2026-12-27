"""`service_contract`: what every service must do (docs/17 · Services of a run)."""

from __future__ import annotations

import inspect
import json
import os
import socket
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from skein.builtin.serve import serve
from skein.env.config import DriverBinding
from skein.env.settings import Resolved
from skein.executors.local import LocalExecutor, LocalHandle
from skein.model.definitions import DriverDef
from skein.model.settings import SettingDef
from skein.registry.bindings import driver_contract
from skein.registry.discover import load_driver_contracts
from skein.registry.variables import with_variables
from skein.sdk.loading import load_symbol
from skein.sdk.services import Service, load_service, settings_of
from skein.sdk.settings import build_settings, settings_defs
from skein.storage.services import ADDRESS, BINDING, READY, read_json, state_path, write_json
from skein.testing.executor_suite import _Bench

NAME = "contract"


class _Executor(LocalExecutor):
    """Its workers find the module of a service that a test file defines."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self.folder = folder

    def base_env(self) -> dict[str, str]:
        paths = [self.folder, *(path for path in sys.path if path)]
        return {**super().base_env(), "PYTHONPATH": os.pathsep.join(paths)}


class _Job:
    """The job of one service, as the engine runs it, and what its worker says."""

    def __init__(self, service: Service, folder: Path) -> None:
        cls = type(service)
        values, secrets = _settings(service)
        variables = {path: f"SKEIN_CONTRACT_{i}" for i, path in enumerate(secrets)}
        self.secrets = list(secrets.values())
        folder.mkdir(parents=True, exist_ok=True)
        self.bench = _Bench(
            lambda: _Executor(_import_folder(cls)), folder, None, {}, {}, "SKEIN_CONTRACT_SECRET"
        )
        for path, value in secrets.items():
            self.bench.environment[variables[path]] = value
        given = {
            "name": NAME,
            "use": f"{cls.__module__}:{cls.__qualname__}",
            "settings": values,
            "secret_settings": variables,
            "restarts": 0,
        }
        job = self.bench.job(serve, service=given)
        job.env.update({name: name for name in variables.values()})
        job.secret_names.extend(variables.values())
        for name, secret in _named(cls, values).items():
            if name in self.bench.environment:
                job.env[name] = name
                if secret:
                    job.secret_names.append(name)
                    self.secrets.append(self.bench.environment[name])
        self.folder = str(job.options["logdir"])
        handle = self.bench.executor.submit(job)
        assert isinstance(handle, LocalHandle)
        self.handle = handle
        self.address = str(self.bench.executor.address(handle, int(service.port)))
        write_json(self.bench.store, f"{self.folder}/{ADDRESS}", {"address": self.address})

    @property
    def state(self) -> str | None:
        found = read_json(self.bench.store, state_path(NAME))
        return None if found is None else str(found["state"])

    def until_ready(self, seconds: float) -> dict[str, Any]:
        """The driver of the service, once it is ready."""
        until = time.monotonic() + seconds
        while self.state != READY:
            ended = self.bench.executor.wait_any([self.handle], 0.05)
            assert ended is None, f"the service ended: {ended and ended[1].message}\n{self.log()}"
            assert time.monotonic() < until, f"not ready after {seconds:g} s\n{self.log()}"
        found = read_json(self.bench.store, f"{self.folder}/{BINDING}")
        assert found is not None
        return found

    def log(self) -> str:
        return "\n".join(self.bench.executor.logs(self.handle))

    def stop(self) -> None:
        self.bench.executor.cancel(self.handle)


def service_contract(make_service: Callable[[], Service], *, ready_s: float = 60.0) -> type:
    """A test class for the services that `make_service` gives, each with its `config` set. A
    service must be ready within `ready_s` and listen on a port that nothing else uses."""

    class Contract:
        @pytest.fixture
        def job(self, tmp_path: Path) -> Iterator[_Job]:
            job = _Job(make_service(), tmp_path / "bench")
            yield job
            job.stop()

        def test_a_project_can_name_it(self) -> None:
            cls = type(make_service())
            assert load_service(f"{cls.__module__}:{cls.__qualname__}", Path.cwd()) is cls

        def test_its_contract_is_a_driver_contract(self) -> None:
            assert _contract(make_service()).capabilities

        def test_its_port_is_a_port(self) -> None:
            port = make_service().port
            assert isinstance(port, int) and 0 < port < 65536, port

        def test_it_is_not_ready_before_it_serves(self) -> None:
            service = make_service()
            try:
                answer = service.ready()
            except Exception:
                return  # the same as no
            assert not answer, "ready() says yes and serve() was not called"

        def test_it_becomes_ready_and_goes_on(self, job: _Job) -> None:
            job.until_ready(ready_s)
            assert job.bench.executor.wait_any([job.handle], 1.0) is None, job.log()

        def test_it_listens_on_its_port(self, job: _Job) -> None:
            job.until_ready(ready_s)
            host, _, port = job.address.rpartition(":")
            socket.create_connection((host, int(port)), timeout=10).close()

        def test_its_binding_is_a_driver_of_its_contract(self, job: _Job) -> None:
            binding = job.until_ready(ready_s)
            driver: Any = load_symbol(binding["use"], Path.cwd())
            offered = {cap.name for cap in driver.contract().capabilities}
            missing = {cap.name for cap in _contract(make_service()).capabilities} - offered
            assert not missing, f"{binding['use']} has no {', '.join(sorted(missing))}"
            config, values = settings_of(driver), binding.get("settings", {})
            if config is None:
                assert not values, f"{binding['use']} has no Config, and gets settings"
            else:
                build_settings(config, values)

        def test_its_binding_holds_no_secret(self, job: _Job) -> None:
            text = json.dumps(job.until_ready(ready_s))
            assert not any(secret in text for secret in job.secrets if secret)

        def test_it_ends_when_it_is_stopped(self, job: _Job) -> None:
            job.until_ready(ready_s)
            began = time.monotonic()
            job.stop()
            assert time.monotonic() - began < 15
            host, _, port = job.address.rpartition(":")
            with pytest.raises(OSError):
                socket.create_connection((host, int(port)), timeout=1).close()

        def test_it_starts_again_on_the_same_port(self, job: _Job, tmp_path: Path) -> None:
            job.until_ready(ready_s)
            job.stop()
            again = _Job(make_service(), tmp_path / "again")
            try:
                again.until_ready(ready_s)
            finally:
                again.stop()

    return Contract


def _import_folder(cls: type) -> str:
    """The folder from which `import` finds the module of a class."""
    file = Path(inspect.getfile(cls)).resolve()
    if file.name == "__init__.py":
        file = file.parent
    return str(file.parents[cls.__module__.count(".")])


def _contract(service: Service) -> DriverDef:
    name = service.contract
    if ":" in name:
        return driver_contract(DriverBinding(name), Path.cwd()).contract()
    known = load_driver_contracts([])
    assert name in known, f"no installed driver package offers {name!r}"
    return known[name]


def _named(cls: type, values: dict[str, Any]) -> dict[str, bool]:
    """The variables that the settings name, and whether each is a secret."""
    config = settings_of(cls)
    defs = settings_defs(config) if config is not None else ()
    return with_variables(Resolved(values), NAME, defs, os.environ, (), {"": NAME}).variables


def _settings(service: Service) -> tuple[dict[str, Any], dict[str, str]]:
    """The settings of a service that is made: its values, and its secrets by path."""
    config = settings_of(type(service))
    secrets: dict[str, str] = {}

    def values(found: Any, defs: Sequence[SettingDef], before: str) -> dict[str, Any]:
        given: dict[str, Any] = {}
        for item in defs:
            value = getattr(found, item.name)
            if item.children and value is not None:
                given[item.name] = values(value, item.children, f"{before}{item.name}.")
            elif not item.secret:
                given[item.name] = value
            elif value is not None:
                secrets[f"{before}{item.name}"] = str(value)
        return given

    if config is None:
        return {}, {}
    return values(service.config, settings_defs(config), ""), secrets  # type: ignore[attr-defined]
