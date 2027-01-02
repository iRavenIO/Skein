"""The record of one driver call while it runs (docs/08 · Call records)."""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class Try:
    """One of the times that a call was made."""

    started: datetime
    seconds: float
    kind: str | None  # of its DriverError, `error` for any other exception; None when it worked


@dataclass(frozen=True)
class CallTrace:
    """Where a call stands in the trace of its run, for a service that keeps traces too."""

    trace_id: str  # of the run: 32 hexadecimal digits
    span_id: str  # of this call: 16 hexadecimal digits, as in its record

    @property
    def traceparent(self) -> str:
        """The value of the W3C header of that name."""
        return f"00-{self.trace_id}-{self.span_id}-01"


@dataclass
class OpenCall:
    """A call that is running, and what the driver told about it with `usage`."""

    driver: object
    capability: str
    span_id: str = field(default_factory=lambda: secrets.token_hex(8))
    started: datetime = field(default_factory=lambda: datetime.now(UTC))
    clock: float = field(default_factory=time.monotonic)
    retries: int = 0
    has_slot: bool = False  # of `max_concurrent`
    retrying: bool = False  # one retry loop per call, also around a call inside it
    input_tokens: int | None = None
    output_tokens: int | None = None
    dropped: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    request: dict[str, Any] = field(default_factory=dict)  # every parameter, with defaults
    answer: Any = None  # what the capability gave back
    tries: list[Try] = field(default_factory=list)  # of a call that may be made again

    @property
    def seconds(self) -> float:
        return time.monotonic() - self.clock


Recorder = Callable[[OpenCall, BaseException | None], None]

_open: ContextVar[OpenCall | None] = ContextVar("skein_open_call", default=None)


def current(driver: object) -> OpenCall | None:
    """The call of this driver that is running, or None."""
    call = _open.get()
    return call if call is not None and call.driver is driver else None


@contextmanager
def recorded(driver: object, capability: str, recorder: Recorder | None) -> Iterator[None]:
    """Open a record for the call and give it to `recorder` when the call ends. A driver
    that calls a capability of its own inside one makes a single call."""
    if current(driver) is not None:
        yield
        return
    call = OpenCall(driver, capability)
    token = _open.set(call)
    error: BaseException | None = None
    try:
        yield
    except BaseException as raised:
        error = raised
        raise
    finally:
        _open.reset(token)
        if recorder is not None:
            recorder(call, error)


def add_usage(
    call: OpenCall,
    input_tokens: int | None,
    output_tokens: int | None,
    dropped: tuple[str, ...],
    extra: dict[str, Any],
) -> None:
    if input_tokens is not None:
        call.input_tokens = (call.input_tokens or 0) + input_tokens
    if output_tokens is not None:
        call.output_tokens = (call.output_tokens or 0) + output_tokens
    call.dropped += [name for name in dropped if name not in call.dropped]
    call.extra.update(extra)
