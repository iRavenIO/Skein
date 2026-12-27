"""Tools for testing flows, steps and packages."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from skein.testing.contract import contract_suite
    from skein.testing.driver import driver_for_test
    from skein.testing.executor_suite import executor_contract
    from skein.testing.fakes import fake
    from skein.testing.parts import parts_conformance
    from skein.testing.remote_executor import RemoteTestExecutor
    from skein.testing.run import plan_flow, run_flow
    from skein.testing.service_suite import service_contract
    from skein.testing.services import EchoService
    from skein.testing.step import run_step
    from skein.testing.store_suite import store_contract
    from skein.testing.stores import MemoryStore
    from skein.testing.tracer_suite import tracer_contract
    from skein.testing.trigger_suite import trigger_contract

# Each name is loaded when it is used: the registry loads `remote-test` from this package in every
# command, and pytest, which the contracts need, is no dependency of skein.
_MODULES = {
    "EchoService": "services",
    "MemoryStore": "stores",
    "RemoteTestExecutor": "remote_executor",
    "contract_suite": "contract",
    "driver_for_test": "driver",
    "executor_contract": "executor_suite",
    "fake": "fakes",
    "parts_conformance": "parts",
    "plan_flow": "run",
    "run_flow": "run",
    "run_step": "step",
    "service_contract": "service_suite",
    "store_contract": "store_suite",
    "tracer_contract": "tracer_suite",
    "trigger_contract": "trigger_suite",
}

__all__ = [
    "EchoService",
    "MemoryStore",
    "RemoteTestExecutor",
    "contract_suite",
    "driver_for_test",
    "executor_contract",
    "fake",
    "parts_conformance",
    "plan_flow",
    "run_flow",
    "run_step",
    "service_contract",
    "store_contract",
    "tracer_contract",
    "trigger_contract",
]


def __getattr__(name: str) -> Any:
    if name not in _MODULES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f"{__name__}.{_MODULES[name]}"), name)
    globals()[name] = value
    return value
