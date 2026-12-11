"""Result, Outcome and Failure."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from skein.model.protocols import OutlineSource

REASONS = frozenset(
    {"failed", "error", "timeout", "crashed", "vetoed", "loop_cap", "interrupted", "fail_line"}
)


def _check_reason(reason: str | None) -> None:
    if reason is not None and reason not in REASONS:
        raise ValueError(f"unknown failure reason {reason!r}; use one of {sorted(REASONS)}")


@dataclass(frozen=True)
class Result:
    """What a step returns: a code, outputs and metrics."""

    code: int = 0
    outputs: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    reason: str | None = None
    message: str | None = None
    retryable: bool = True
    skipped: bool = False
    pending: bool = False
    cached: bool = False  # the result came from the result cache; the step did not run

    @classmethod
    def fail(cls, message: str) -> Result:
        return cls(1, reason="failed", message=message)

    @classmethod
    def skip(cls, reason: str) -> Result:
        return cls(0, message=reason, skipped=True)

    def __post_init__(self) -> None:
        if isinstance(self.code, bool) or not isinstance(self.code, int):
            raise TypeError(f"a step code is an int, not {type(self.code).__name__}")
        if not 0 <= self.code <= 99:
            raise ValueError(f"a step code is between 0 and 99, not {self.code}")
        _check_reason(self.reason)


@dataclass(frozen=True)
class Failure:
    """Why a line failed."""

    reason: str
    message: str = ""
    code: int | None = None
    attempt: int | None = None
    step: str | None = None  # the line that failed first, kept as the failure moves outward

    def __post_init__(self) -> None:
        _check_reason(self.reason)

    def details(self) -> dict[str, Any]:
        """What `{run.failure.*}` resolves from."""
        return {"step": self.step, "reason": self.reason, "message": self.message}


@dataclass(frozen=True)
class Outcome:
    """How a line ended, as the kind reports it to the engine."""

    status: Literal["ok", "failed", "paused"]
    result: Result | None = None
    failure: Failure | None = None
    action: Any = None  # a frame action of the scenario kind; defined by the engine

    @classmethod
    def ok(cls, result: Result, action: Any = None) -> Outcome:
        return cls("ok", result=result, action=action)

    @classmethod
    def failed(cls, failure: Failure, action: Any = None) -> Outcome:
        return cls("failed", failure=failure, action=action)

    @classmethod
    def paused(cls) -> Outcome:
        return cls("paused")

    @property
    def is_ok(self) -> bool:
        return self.status == "ok"

    @property
    def is_failed(self) -> bool:
        return self.status == "failed"

    @property
    def is_paused(self) -> bool:
        return self.status == "paused"


@dataclass(frozen=True)
class WaitState:
    """Where a wait line is: its deadline, the checks so far and the failed checks in a row.
    It is journaled in `wait.checked`, so a paused or interrupted wait can go on."""

    deadline: datetime
    checks: int = 0
    failures: int = 0
    next_check: datetime | None = None
    # False from the start of the line until `begin` has finished (journaled before it runs).
    begun: bool = True


@dataclass(frozen=True)
class FrameRequest:
    """What a scenario line asks of the frame stack. The engine turns it into an action."""

    kind: Literal["jump", "call", "each", "return"]
    scenario: str = ""
    source: OutlineSource | None = None  # for "each"
    var: str = ""
    value: Any = None
