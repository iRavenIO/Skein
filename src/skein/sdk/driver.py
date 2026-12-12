"""Driver, capability and the driver store."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import is_dataclass
from pathlib import Path
from typing import Any, ClassVar, Protocol, TypeVar, get_type_hints

from skein.model.definitions import CapabilityDef, DriverDef
from skein.model.settings import SettingDef
from skein.sdk.settings import Settings, settings_defs

F = TypeVar("F", bound=Callable[..., Any])


def capability(read_only: bool = False, idempotent: bool = False) -> Callable[[F], F]:
    def decorate(fn: F) -> F:
        fn.__dict__["_skein_capability"] = (read_only, idempotent or read_only)
        return fn

    return decorate


class DriverError(Exception):
    def __init__(self, message: str, retryable: bool = True) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable


def map_strings(value: Any, fn: Callable[[str], str]) -> Any:
    """Apply `fn` to every string of a JSON value, keys included."""
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [map_strings(item, fn) for item in value]
    if isinstance(value, dict):
        return {map_strings(k, fn): map_strings(v, fn) for k, v in value.items()}
    return value


class DriverStore:
    def __init__(self, root: str | Path, mask: Callable[[str], str] | None = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.mask = mask or (lambda value: value)

    @staticmethod
    def key(*parts: object) -> str:
        data = json.dumps(parts, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(data.encode()).hexdigest()

    def _path(self, key: str) -> Path:
        return self.root / (self.key(key) + ".json")

    def get(self, key: str) -> Any:
        try:
            return json.loads(self._path(key).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def put(self, key: str, value: object) -> None:
        data = json.dumps(map_strings(value, self.mask), ensure_ascii=False, allow_nan=False)
        fd, name = tempfile.mkstemp(dir=self.root, prefix=".write-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self._path(key))
        finally:
            Path(name).unlink(missing_ok=True)

    def get_or(self, key: str, fn: Callable[[], Any]) -> Any:
        if self._path(key).exists():
            return self.get(key)
        value = fn()
        self.put(key, value)
        return value

    def record_call(self, name: str, kwargs: dict[str, Any]) -> None:
        with (self.root / "calls.jsonl").open("a", encoding="utf-8") as stream:
            masked = map_strings([name, kwargs], self.mask)
            stream.write(json.dumps(masked, ensure_ascii=False, allow_nan=False) + "\n")


class DriverLog(Protocol):
    """What a driver may call on `self.log` (the worker gives it a `StepLog`)."""

    def debug(self, message: str, /, *args: object, **fields: object) -> None: ...

    def info(self, message: str, /, *args: object, **fields: object) -> None: ...

    def warning(self, message: str, /, *args: object, **fields: object) -> None: ...

    def error(self, message: str, /, *args: object, **fields: object) -> None: ...

    def exception(self, message: str, /, *args: object, **fields: object) -> None: ...

    def bind(self, **fields: object) -> DriverLog: ...


class DriverMetrics(Protocol):
    """What a driver may call on `self.metrics`: the step's own `ctx.metrics`."""

    def add(self, name: str, number: float) -> None: ...


class Driver:
    env: ClassVar[list[str]] = []
    # Optional features (docs/08 · Features): a contract lists the ones it knows, an
    # implementation the ones it offers. Not a capability: a step reads it freely.
    features: ClassVar[frozenset[str]] = frozenset()
    store: DriverStore | None = None
    # Services the worker sets before a step method runs (docs/17); `None` outside a job.
    config: Settings | None = None
    log: DriverLog | None = None
    metrics: DriverMetrics | None = None
    project_root: Path | None = None
    calls: list[tuple[str, dict[str, Any]]]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for name, method in cls.__dict__.items():
            flags = getattr(method, "_skein_capability", None)
            if flags is None:
                continue
            for base in cls.__mro__[1:]:
                inherited = getattr(base.__dict__.get(name), "_skein_capability", None)
                if inherited is not None and flags != inherited:
                    raise TypeError(f"capability {name} must keep its contract flags")

    @classmethod
    def settings(cls) -> tuple[SettingDef, ...]:
        """The defs of `cls.Config`, or `()` when the class declares none."""
        config = getattr(cls, "Config", None)
        if isinstance(config, type) and issubclass(config, Settings):
            return settings_defs(config)
        return ()

    @classmethod
    def contract_class(cls) -> type[Driver]:
        for base in reversed(cls.__mro__):
            if issubclass(base, Driver) and any(
                hasattr(value, "_skein_capability") for value in base.__dict__.values()
            ):
                return base
        raise TypeError(f"{cls.__name__} has no driver contract")

    @classmethod
    def contract(cls) -> DriverDef:
        contract = cls.contract_class()
        capabilities = []
        for name, method in contract.__dict__.items():
            flags = getattr(method, "_skein_capability", None)
            if flags is None:
                continue
            signature = inspect.signature(method)
            returns = get_type_hints(method).get("return")
            return_name = (
                f"{returns.__module__}:{returns.__qualname__}"
                if isinstance(returns, type) and is_dataclass(returns)
                else None
            )
            capabilities.append(
                CapabilityDef(
                    name,
                    flags[0],
                    flags[1],
                    tuple(p for p in signature.parameters if p != "self"),
                    return_name,
                )
            )
        return DriverDef(
            f"{contract.__module__}:{contract.__qualname__}",
            tuple(contract.env),
            tuple(capabilities),
        )

    @classmethod
    def implements(cls, other_contract: type[Driver] | DriverDef) -> bool:
        wanted = other_contract.contract() if isinstance(other_contract, type) else other_contract
        actual = cls.contract()
        return actual.name == wanted.name and all(
            actual.capability(cap.name) == cap for cap in wanted.capabilities
        )
