"""Call-level retries (docs/08 · Retries of a call): one mechanism for every driver."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

from skein.sdk.driver import RETRYABLE_KINDS, DriverError, DriverLog

T = TypeVar("T")


def call_with_retry(
    fn: Callable[[], T],
    *,
    attempts: int,
    max_wait_s: float,
    log: DriverLog | None,
    on_retry: Callable[[DriverError, int, float], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    rand: Callable[[], float] = random.random,
) -> T:
    """`fn()`, called again while it raises a `DriverError` that may pass: at most
    `attempts` calls. Between two calls it waits what the provider asked for, else a random
    time up to 1 s, 2 s, 4 s and so on; never longer than `max_wait_s`."""
    attempt = 1
    while True:
        try:
            return fn()
        except DriverError as error:
            passing = error.kind in RETRYABLE_KINDS and error.retryable
            if not passing or attempt >= attempts:
                raise
            if error.retry_after_s is not None:
                wait = min(max_wait_s, max(0.0, error.retry_after_s))
            else:
                wait = rand() * min(max_wait_s, 2.0 ** (attempt - 1))
            if log is not None:
                log.warning(
                    "try %d failed (%s), again in %.1f s: %s",
                    attempt,
                    error.kind,
                    wait,
                    error.message,
                    kind=error.kind,
                    attempt=attempt,
                    wait_s=wait,
                )
            if on_retry is not None:
                on_retry(error, attempt, wait)
        sleep(wait)
        attempt += 1
