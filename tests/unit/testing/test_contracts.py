"""The contract suites of stores and executors, on what the core has itself."""

from __future__ import annotations

import inspect
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pytest

from skein import Driver, capability
from skein.env.config import ExecutorInstance
from skein.executors.local import LocalExecutor
from skein.registry.stores import StoreAccess
from skein.sdk.settings import setting
from skein.testing import (
    EchoService,
    MemoryStore,
    RemoteTestExecutor,
    executor_contract,
    service_contract,
    store_contract,
)
from skein.testing.contract import matches, sample
from skein.testing.service_suite import _Job
from skein.testing.services import free_port

URL = f"memory://contract-{uuid4().hex}"
TestMemoryStore = store_contract(lambda: MemoryStore().open(URL, {}))


def plain() -> Any:
    root = MemoryStore.root(f"{URL}-plain")
    root.conditional = False
    return root


TestStoreWithoutConditions = store_contract(plain)
# The store as the core opens it: what the plugin raises is a `StoreError`.
TestStoreAsOpened = store_contract(lambda: StoreAccess(URL).open({}))
TestLocal = executor_contract(LocalExecutor)
TestRemote = executor_contract(RemoteTestExecutor)


def in_image() -> RemoteTestExecutor:
    config = ExecutorInstance("far", "remote-test", ("gpu",), store="sync", project="image")
    return RemoteTestExecutor(config)


TestRemoteWithImage = executor_contract(in_image)


PORT = free_port()
TestEcho = service_contract(lambda: made(EchoService, port=PORT))


def made(cls: type, **settings: Any) -> Any:
    service: Any = cls()
    service.config = cls.Config(**settings)  # type: ignore[attr-defined]
    return service


class Keyed(EchoService):
    class Config(EchoService.Config):
        key: str = setting(secret=True)
        leak: bool = False

    def binding(self, address: str) -> dict[str, Any]:
        found = super().binding(address)
        if self.config.leak:  # type: ignore[attr-defined]
            found["settings"]["base_url"] += self.config.key  # type: ignore[attr-defined]
        return found


TestKeyed = service_contract(lambda: made(Keyed, port=PORT, key="k-1234"))


class Reads(EchoService):
    """Needs a variable that its settings name, and can give its secret away."""

    class Config(EchoService.Config):
        env: list[str] = setting([], variables=True)
        leak: bool = False

    def serve(self) -> None:
        assert os.environ["CONTRACT_HOST"] == "here"
        super().serve()

    def binding(self, address: str) -> dict[str, Any]:
        found = super().binding(address)
        if self.config.leak:  # type: ignore[attr-defined]
            found["settings"]["base_url"] += os.environ["CONTRACT_TOKEN"]
        return found


READS = ["CONTRACT_HOST", "CONTRACT_TOKEN:secret", "CONTRACT_NOT_SET"]


def test_the_service_contract_gives_the_variables_that_a_service_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A secret variable is named and its value stays out of the settings."""
    monkeypatch.setenv("CONTRACT_HOST", "here")
    monkeypatch.setenv("CONTRACT_TOKEN", "t-1234")
    monkeypatch.delenv("CONTRACT_NOT_SET", raising=False)
    job = _Job(made(Reads, port=free_port(), env=READS), tmp_path / "1")
    try:
        job.until_ready(30)
        assert "t-1234" in job.secrets
    finally:
        job.stop()
    ready = "test_it_becomes_ready_and_goes_on"
    service_refuses(Reads, ready, tmp_path / "2", env=READS, leak=True)
    service_refuses(Reads, ready, tmp_path / "3", env=[])


class Other(Driver):
    @capability(read_only=True)
    def look(self) -> str:
        return ""


class WrongDriver(EchoService):
    def binding(self, address: str) -> dict[str, Any]:
        return {"use": f"{__name__}:Other", "settings": {}}


class Hasty(EchoService):
    def ready(self) -> bool:
        return True


def service_refuses(cls: type, test: str, tmp_path: Path, **settings: Any) -> None:
    contract = service_contract(lambda: made(cls, port=free_port(), **settings), ready_s=2)
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        if "job" not in inspect.signature(getattr(contract, test)).parameters:
            getattr(contract(), test)()
            return
        job = _Job(made(cls, port=free_port(), **settings), tmp_path / "bench")
        try:
            getattr(contract(), test)(job)
        finally:
            job.stop()


def test_the_service_contract_finds_faults(tmp_path: Path) -> None:
    ready = "test_it_becomes_ready_and_goes_on"
    service_refuses(EchoService, ready, tmp_path / "1", never_ready=True)
    service_refuses(EchoService, ready, tmp_path / "2", fail=True)
    service_refuses(Keyed, ready, tmp_path / "3", key="k-1234", leak=True)
    service_refuses(Hasty, "test_it_is_not_ready_before_it_serves", tmp_path / "4")
    service_refuses(WrongDriver, "test_its_binding_is_a_driver_of_its_contract", tmp_path / "5")


def refuses(contract: type, test: str, *arguments: Any) -> None:
    with pytest.raises((AssertionError, KeyError, pytest.fail.Exception)):
        getattr(contract(), test)(*arguments)


def broken(**methods: Callable[..., Any]) -> tuple[type, Any]:
    root = MemoryStore.root(f"memory://broken-{uuid4().hex}")
    for name, method in methods.items():
        setattr(root, name, method)
    return store_contract(lambda: root), root


def test_the_store_contract_finds_faults(tmp_path: Any) -> None:
    contract, root = broken(list=lambda prefix: ["b", "a"])
    refuses(contract, "test_the_list_is_in_order", root, "p/")
    contract, root = broken(put=lambda key, data, if_absent=False: True)
    refuses(contract, "test_what_is_put_is_there", root, "p/")
    refuses(contract, "test_a_put_on_a_condition", root, "p/")
    contract, root = broken(download=lambda key, to: to.write_bytes(b""))
    refuses(contract, "test_a_large_file", root, "p/", tmp_path)


def test_a_folder_does_not_serve_workers_elsewhere(tmp_path: Any) -> None:
    contract = executor_contract(RemoteTestExecutor, store_url=f"file://{tmp_path}")
    bench = vars(contract)["bench"]._get_wrapped_function()
    with pytest.raises(ValueError, match="needs a store_url that is no folder"):
        bench(contract(), tmp_path)


def test_what_the_local_executor_says_is_missing() -> None:
    for make in (LocalExecutor, RemoteTestExecutor):
        executor = make()
        executor.environment = {"HERE": "x"}
        assert executor.check_secrets(["B", "HERE", "A"]) == ["B", "A"]


def test_a_literal_type_is_made_and_matched() -> None:
    hint = Literal["a", "b"]
    assert sample(hint) == "a"
    assert matches("b", hint) and not matches("c", hint)
    assert matches(["a"], list[hint]) and not matches(["c"], list[hint])
