"""Run pipelines from checked flow files."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from skein.api import Skein
    from skein.model.interface import INTERFACE, interface
    from skein.sdk.driver import Driver, ModelRefusal, capability
    from skein.sdk.result import Result, Skip
    from skein.sdk.settings import Settings, setting
    from skein.sdk.step import (
        File,
        Given,
        Otherwise,
        Retry,
        Start,
        Then,
        Wait,
        Watch,
        When,
        given,
        otherwise,
        start,
        then,
        wait,
        watch,
        when,
    )
    from skein.sdk.values import Chunk, Folder, Rows, Slice
    from skein.worker.log import StepLog

__all__ = [
    "Skein",
    "INTERFACE",
    "interface",
    "Driver",
    "capability",
    "ModelRefusal",
    "Result",
    "Skip",
    "Settings",
    "setting",
    "StepLog",
    "File",
    "Folder",
    "Rows",
    "Slice",
    "Chunk",
    "Retry",
    "Then",
    "Wait",
    "Watch",
    "When",
    "Given",
    "Start",
    "Otherwise",
    "given",
    "otherwise",
    "start",
    "then",
    "wait",
    "watch",
    "when",
]

__version__ = "0.11.2"

# Where each public name lives. A name is imported when it is first used, so a worker, which
# imports this package too, never loads the planner, the engine or the API.
_STEP = "skein.sdk.step"
_MODULES = {
    "Skein": "skein.api",
    "INTERFACE": "skein.model.interface",
    "interface": "skein.model.interface",
    "Driver": "skein.sdk.driver",
    "capability": "skein.sdk.driver",
    "ModelRefusal": "skein.sdk.driver",
    "Result": "skein.sdk.result",
    "Skip": "skein.sdk.result",
    "Settings": "skein.sdk.settings",
    "setting": "skein.sdk.settings",
    "StepLog": "skein.worker.log",
    "Rows": "skein.sdk.values",
    "Slice": "skein.sdk.values",
    "Chunk": "skein.sdk.values",
    "Folder": "skein.sdk.values",
}


def __getattr__(name: str) -> Any:
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(_MODULES.get(name, _STEP)), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*__all__, *globals()})
