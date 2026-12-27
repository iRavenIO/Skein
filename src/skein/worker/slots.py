"""At most `max_concurrent` calls of a binding at a time (docs/08 · Calls at the same time)."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from skein.storage.lock import RunLocked, give_back, take

SLOTS = ".slots"  # in the run store, beside the runs: all runs of the project share them
POLL_S = 0.05


def slots(folder: Path, limit: int) -> Callable[[], AbstractContextManager[float]]:
    """What a driver holds during a call: one of the lock files `1.lock` to `<limit>.lock` of
    its binding. Entering it waits for a free one and gives the seconds that took."""

    @contextmanager
    def slot() -> Iterator[float]:
        begin = time.monotonic()
        waits = False
        while (found := _free(folder, limit)) is None:
            time.sleep(POLL_S)
            waits = True
        waited = time.monotonic() - begin if waits else 0.0
        try:
            yield waited
        finally:
            give_back(*found)

    return slot


def _free(folder: Path, limit: int) -> tuple[Path, int] | None:
    for number in range(1, limit + 1):
        path = folder / f"{number}.lock"
        try:
            return path, take(path)
        except RunLocked:
            continue
    return None
