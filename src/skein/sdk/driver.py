"""Driver, capability and the driver store."""

from __future__ import annotations

import functools
import hashlib
import inspect
import json
import os
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass, is_dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar, Protocol, TypeVar, cast, get_type_hints

from skein.env.masking import MASK, Masker
from skein.model.definitions import CapabilityDef, DriverDef
from skein.model.result import DRIVER_KINDS
from skein.model.settings import GROUP, SettingDef
from skein.sdk.calls import CallTrace, Recorder, Try, add_usage, current, recorded
from skein.sdk.settings import Settings, settings_defs

F = TypeVar("F", bound=Callable[..., Any])


def capability(
    read_only: bool = False, idempotent: bool = False, answer_schema: str | None = None
) -> Callable[[F], F]:
    """Mark a method of a contract as a capability. `answer_schema` names the parameter
    that holds a JSON schema for the answer; a fake checks its scripted answer against it."""

    def decorate(fn: F) -> F:
        if answer_schema is not None and answer_schema not in inspect.signature(fn).parameters:
            raise TypeError(f"capability {fn.__name__} has no parameter {answer_schema!r}")
        fn.__dict__["_skein_capability"] = (read_only, idempotent or read_only)
        fn.__dict__["_skein_answer_schema"] = answer_schema
        return cast(F, _checked(fn))

    return decorate


def _checked(fn: Callable[..., Any]) -> Callable[..., Any]:
    """The capability method with the contract's `precheck` before it, tried again when it
    is safe to repeat (`skein.sdk.retry`). Only the method a caller sees does this:
    `super().ask()` inside a driver neither checks nor retries."""
    name = fn.__name__
    signature = inspect.signature(fn)

    @functools.wraps(fn)
    def call(self: Driver, *args: Any, **kwargs: Any) -> Any:
        if getattr(type(self), name, None) is not call:
            return fn(self, *args, **kwargs)
        with recorded(self, name, self.recorder):
            bound = signature.bind(self, *args, **kwargs)
            bound.apply_defaults()
            params = dict(list(bound.arguments.items())[1:])
            running = current(self)
            # A capability that calls another one of its driver makes one call: the outer one.
            outer = running if running is not None and running.capability == name else None
            if outer is not None and not outer.request:
                outer.request = params
            self.precheck(name, params)
            with _slot(self):
                inside = running is not None and running.retrying
                if inside or self.call_retries <= 1 or not _repeatable(type(self), name):
                    answer = fn(self, *args, **kwargs)
                else:
                    answer = _retried(self, lambda: fn(self, *args, **kwargs))
            if outer is not None:
                outer.answer = answer
            return answer

    call.__dict__["_skein_checked"] = call  # its own, not one copied from a wrapped method
    return call


@contextmanager
def _slot(driver: Driver) -> Iterator[None]:
    """Hold one of the binding's `max_concurrent` slots. A call inside a call of the same
    driver has the slot already."""
    running = current(driver)
    if driver.slot is None or running is None or running.has_slot:
        yield
        return
    with driver.slot() as waited:
        running.has_slot = True
        if waited:
            running.extra["waited_s"] = round(waited, 3)
        yield


KINDS = DRIVER_KINDS
RETRYABLE_KINDS = ("rate_limit", "timeout", "unavailable")


def capability_flags(cls: type, name: str) -> tuple[bool, bool]:
    """`read_only` and `idempotent` of a capability, as the contract marks it. A method that no
    contract marks counts as one that changes something."""
    marks = (getattr(base.__dict__.get(name), "_skein_capability", None) for base in cls.__mro__)
    return next((mark for mark in marks if mark is not None), (False, False))


def _repeatable(cls: type[Driver], name: str) -> bool:
    """Whether the contract marks the capability as safe to repeat."""
    return capability_flags(cls, name)[1]


def _retried(driver: Driver, call: Callable[[], Any]) -> Any:
    from skein.sdk.retry import call_with_retry  # it needs the names of this module

    def count(error: DriverError, attempt: int, wait: float) -> None:
        if driver.metrics is not None:
            driver.metrics.add("driver_retries", 1)
        running = current(driver)
        if running is not None:
            running.retries += 1

    running = current(driver)
    if running is not None:
        running.retrying = True

    def once() -> Any:
        started, clock = datetime.now(UTC), time.monotonic()
        kind: str | None = "error"
        try:
            answer = call()
            kind = None
            return answer
        except DriverError as error:
            kind = error.kind
            raise
        finally:
            if running is not None:
                running.tries.append(Try(started, time.monotonic() - clock, kind))

    try:
        return call_with_retry(
            once,
            attempts=driver.call_retries,
            max_wait_s=driver.call_retry_max_wait_s,
            log=driver.log,
            on_retry=count,
        )
    finally:
        if running is not None:
            running.retrying = False


class DriverError(Exception):
    """A call that failed, with one of `KINDS` (docs/08 · Errors). Without `retryable` it
    follows the kind; without a kind, `retryable=False` means `invalid_request` and
    anything else `unavailable`. `retry_after_s`: the wait the provider asked for.
    `data`: facts about the failure for the step that catches it, such as `{"status": 404}`;
    also in the call record, masked."""

    def __init__(
        self,
        message: str,
        retryable: bool | None = None,
        kind: str | None = None,
        retry_after_s: float | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if kind is None:
            kind = "invalid_request" if retryable is False else "unavailable"
        if kind not in KINDS:
            raise ValueError(f"unknown driver error kind {kind!r}; use one of {', '.join(KINDS)}")
        self.message = message
        self.kind = kind
        self.retryable = kind in RETRYABLE_KINDS if retryable is None else retryable
        self.retry_after_s = retry_after_s
        self.data: dict[str, Any] = dict(data or {})


class ModelRefusal(DriverError):
    """The model declined to answer: asking again gives the same answer."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False, kind="refusal")


def map_strings(value: Any, fn: Callable[[str], str]) -> Any:
    """Apply `fn` to every string of a JSON value, keys included."""
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [map_strings(item, fn) for item in value]
    if isinstance(value, dict):
        return {map_strings(k, fn): map_strings(v, fn) for k, v in value.items()}
    return value


def _record(value: object) -> Any:
    """A dataclass instance, such as an argument of a call, as the JSON object of its fields."""
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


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
        # Plain JSON first: the mask does not look inside a dataclass or a tuple.
        plain = json.loads(json.dumps([name, kwargs], default=_record, allow_nan=False))
        with (self.root / "calls.jsonl").open("a", encoding="utf-8") as stream:
            masked = map_strings(plain, self.mask)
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


@dataclass(frozen=True)
class ProbeRow:
    """One way of using a driver that `Driver.probe` tried (docs/17 · Probe)."""

    name: str
    works: bool
    seconds: float = 0.0
    error_kind: str = ""
    detail: str = ""


@lru_cache(maxsize=2)
def _own_masker(secrets: tuple[str, ...]) -> Masker:
    """The masker of a driver outside a job, built once for each set of secrets."""
    return Masker(secrets)


def _secret_texts(
    values: object, defs: Iterable[SettingDef], secret: bool = False
) -> Iterator[str]:
    """The texts of the secret settings in a `Config`, those in its groups too."""
    for item in defs:
        value = getattr(values, item.name)
        hidden = secret or item.secret
        if item.type == GROUP:
            yield from _secret_texts(value, item.children, hidden)
        elif hidden and value is not None:
            yield from _texts(value)


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list | tuple):
        for item in value:
            yield from _texts(item)
    else:
        yield str(value)


class Driver:
    env: ClassVar[list[str]] = []
    # Optional features (docs/08 · Features): a contract lists the ones it knows, an
    # implementation the ones it offers. Not a capability: a step reads it freely.
    features: ClassVar[frozenset[str]] = frozenset()
    # For `skein uses` (docs/08 · What a project uses): the parameters of capabilities that
    # name a host, and `config.<field>` for a setting that does. None: the driver does not say.
    host_parameters: ClassVar[tuple[str, ...] | None] = None
    # The parameters whose literal values `skein uses` lists under the contract.
    contract_values: ClassVar[tuple[str, ...]] = ()
    # True on the drivers `fake()` builds: their answers are scripted and no setting applies.
    scripted: ClassVar[bool] = False
    store: DriverStore | None = None
    # Services the worker sets before a step method runs (docs/17); `None` outside a job.
    config: Settings | None = None
    # The hash of the ONCE record of the job, as `ctx.once_key`, for a service that takes an
    # idempotency key. None for a job without a record.
    once_key: str | None = None
    # Retries of one call; the worker sets the values of the binding's settings.
    call_retries: int = 1
    call_retry_max_wait_s: float = 60.0
    # Waits for a free slot when the binding has `max_concurrent`; gives the seconds.
    slot: Callable[[], AbstractContextManager[float]] | None = None
    log: DriverLog | None = None
    metrics: DriverMetrics | None = None
    hide_secret: Callable[[str], None] | None = None  # gives a secret to the job's masker
    job_excerpt: Callable[[str, int], str] | None = None  # masks and cuts as the job does
    recorder: Recorder | None = None  # gets every call when it ends (docs/08 · Call records)
    line_trace: str | None = None  # the `traceparent` of the line that the job runs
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
        # An implementation writes its methods without `@capability`.
        names = {
            name
            for base in cls.__mro__
            for name, method in base.__dict__.items()
            if hasattr(method, "_skein_capability")
        }
        for name in names:
            method = getattr(cls, name)
            if getattr(method, "_skein_checked", None) is not method:
                setattr(cls, name, _checked(method))

    def probe(self) -> list[ProbeRow]:
        """Try the ways this binding can be used, with real calls, for
        `skein config <binding> --probe`. An implementation may have one."""
        raise NotImplementedError

    def precheck(self, capability: str, params: dict[str, Any]) -> None:
        """Called before every capability call, of a real driver and of a fake. A contract
        overrides it and raises `DriverError(kind="invalid_request")` for a call the
        provider would refuse. `params` holds every parameter of the call, with defaults."""

    def secret(self, value: str) -> None:
        """Tell about a secret that the driver made itself, such as a token with a short life,
        before it is used. From then on it is masked in the log, the outputs, the call records
        and the errors of the job, and in the driver store. Outside a run it does nothing."""
        # Kept, because an object may serve several jobs, and each has a masker of its own.
        made = self.__dict__.setdefault("_made_secrets", [])
        if value in made:
            return
        if self.hide_secret is not None:
            self.hide_secret(value)
        made.append(value)  # only now: another call may rely on it being masked

    def hide_with(self, hide: Callable[[str], None]) -> None:
        """For the worker: give `hide` the secrets made so far, and every later one."""
        self.hide_secret = hide
        for value in self.__dict__.get("_made_secrets", ()):
            hide(value)

    def excerpt(self, text: str, limit: int = 300) -> str:
        """A text to show, such as the answer of a service in an error: every secret is
        replaced with `***` first, then the text is made one line without control
        characters, and only then is it shortened. The result has at
        most `limit` characters, and `...` after them when the text goes on. In a job every
        secret that the job masks is replaced, and also the secrets of this driver: its
        secret settings and what `self.secret` was given. Outside a job only those."""
        if not isinstance(text, str):
            raise TypeError(f"excerpt() takes a str, not {type(text).__name__}")
        if limit < 0:
            raise ValueError("the limit of an excerpt cannot be negative")
        if self.config is not None:
            # An object with a `config` of its own may hold secrets that the job was not told.
            for value in _secret_texts(self.config, self.settings()):
                self.secret(value)
        own = self.__dict__.get("_made_secrets", ())
        if self.job_excerpt is None:
            return _own_masker(tuple(own)).excerpt(text, limit)
        # The job's masker has the secrets of this driver too, so one pass finds them all.
        # Without a way to tell it, two passes could leave half of a secret: show nothing.
        if self.hide_secret is None and own and _own_masker(tuple(own)).mask(text) != text:
            return self.job_excerpt(MASK, limit)
        return self.job_excerpt(text, limit)

    @property
    def trace(self) -> CallTrace | None:
        """The place of the running call in the trace of the run: `trace_id`, `span_id` and
        `traceparent`. None outside a call, and outside a job."""
        call = current(self)
        parts = (self.line_trace or "").split("-")
        return CallTrace(parts[1], call.span_id) if call and len(parts) == 4 else None

    def usage(
        self,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        dropped: Iterable[str] = (),
        **extra: Any,
    ) -> None:
        """Tell what the running call used, as soon as the provider says so, also before an
        error is raised. Tokens add up over the tries of one call; `dropped` names settings
        the provider did not accept; anything else is kept in the call record's `extra`."""
        call = current(self)
        if call is None:
            raise RuntimeError("usage() is for a running capability call of this driver")
        add_usage(call, input_tokens, output_tokens, tuple(dropped), extra)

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
                    getattr(method, "_skein_answer_schema", None),
                )
            )
        return DriverDef(
            f"{contract.__module__}:{contract.__qualname__}",
            tuple(contract.env),
            tuple(capabilities),
            None if cls.host_parameters is None else tuple(cls.host_parameters),
            tuple(cls.contract_values),
        )

    @classmethod
    def implements(cls, other_contract: type[Driver] | DriverDef) -> bool:
        wanted = other_contract.contract() if isinstance(other_contract, type) else other_contract
        actual = cls.contract()
        return actual.name == wanted.name and all(
            actual.capability(cap.name) == cap for cap in wanted.capabilities
        )
