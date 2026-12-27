"""What a line asks the engine for while it runs.

A kind runs a line as a generator: it yields a request, and the engine answers it when it is
done. Between the two, the engine can go on with another branch of the run (docs/03 ·
Branches). It stays one thread: only jobs run at the same time."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeVar

from skein.model.job import StepJob

T = TypeVar("T")


@dataclass(frozen=True)
class RunJob:
    """Run a job; the answer is its `Result`."""

    job: StepJob


@dataclass(frozen=True)
class Sleep:
    """Go on after this many seconds: the delay before a retry."""

    seconds: float


@dataclass(frozen=True)
class PauseUntil:
    """Go on at this time: the next check of a `WAIT` line. The answer is False when the run
    stops here instead (`--wait exit`)."""

    until: datetime


@dataclass(frozen=True)
class AfterRuns:
    """Go on when the runs of these parallel scenarios have ended (`AFTER`). The answer is
    None, or the `Failure` when one of them failed."""

    names: tuple[str, ...]


Request = RunJob | Sleep | PauseUntil | AfterRuns
Work = Generator[Request, Any, T]
