"""One engine per run in a remote store: the object `<run id>/engine.lock` (docs/09)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from skein.model.stores import RemoteRoot, StoreError
from skein.storage.segments import JournalError, JournalTaken

RENEW_S = 10.0  # how often an engine says that it lives
STALE_S = 60.0  # after this time without a word, its lock may be taken
SETTLE_S = 1.0  # how long a store without conditions gets to show the write of another engine


class RunLocked(RuntimeError):
    """Another engine holds this run."""


def _now() -> datetime:
    return datetime.now(UTC)


class EngineLock:
    """The lock of one run, held by the engine `engine`, a new id for each start of an engine."""

    def __init__(
        self,
        remote: RemoteRoot,
        run_id: str,
        engine: str | None = None,
        now: Callable[[], datetime] = _now,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.remote, self.run_id, self.key = remote, run_id, f"{run_id}/engine.lock"
        self.engine = engine or uuid4().hex[:12]
        self.now, self.sleep = now, sleep
        self.renewed: datetime | None = None  # None: not held

    @property
    def guaranteed(self) -> bool:
        """Whether the store can keep a second engine out for certain."""
        return self.remote.conditional

    def acquire(self) -> None:
        """Take the lock. `RunLocked` when another engine renewed it less than a minute ago, or
        was faster in taking over an old one."""
        if self._put(first=True):
            return
        holder = self._holder()
        if holder is not None:
            engine, renewed = holder
            age = (self.now() - renewed).total_seconds()
            if age < STALE_S:
                raise RunLocked(
                    f"run {self.run_id} is locked by engine {engine}, which renewed its lock "
                    f"{max(age, 0):.0f} s ago"
                )
        self.remote.delete(self.key)
        if not self._put(first=True):
            holder = self._holder()
            who = f"engine {holder[0]}" if holder is not None else "another engine"
            raise RunLocked(f"run {self.run_id} was just taken by {who}")

    def renew(self) -> None:
        """Say that this engine lives, when it is time to. `JournalTaken` when another engine has
        the lock: it took this one for dead."""
        if self.renewed is None or (self.now() - self.renewed).total_seconds() < RENEW_S:
            return
        try:
            holder = self._holder()
            if holder is None or holder[0] != self.engine:
                self.renewed = None
                who = f"engine {holder[0]} has" if holder is not None else "it no longer has"
                raise JournalTaken(
                    f"another engine went on with run {self.run_id}: {who} the lock in the store. "
                    "This engine stops and leaves the run to it"
                )
            self._put(first=False)
        except StoreError as error:
            raise JournalError(f"cannot renew the lock of the run in the store: {error}") from error

    def release(self) -> None:
        """Remove the lock if it is still that of this engine."""
        if self.renewed is None:
            return
        self.renewed = None
        holder = self._holder()
        if holder is not None and holder[0] == self.engine:
            self.remote.delete(self.key)

    def _put(self, first: bool) -> bool:
        """Write the lock. The first time only when there is none; False when there is one."""
        now = self.now()
        data = json.dumps({"engine": self.engine, "renewed": now.isoformat()}).encode()
        if first and not self.guaranteed:
            if self._holder() is not None:
                return False
            self.remote.put(self.key, data)
            self.sleep(SETTLE_S)
            holder = self._holder()
            if holder is None or holder[0] != self.engine:
                return False
        elif not self.remote.put(self.key, data, if_absent=first):
            # A request that was sent twice finds its own lock.
            holder = self._holder()
            if holder is None or holder[0] != self.engine:
                return False
        self.renewed = now
        return True

    def _holder(self) -> tuple[str, datetime] | None:
        """The engine in the lock and when it renewed it. None when there is no lock, or when
        it holds something that no engine wrote."""
        try:
            data = json.loads(self.remote.get(self.key))
            renewed = datetime.fromisoformat(data["renewed"])
            return str(data["engine"]), renewed if renewed.tzinfo else renewed.replace(tzinfo=UTC)
        except (KeyError, ValueError, TypeError):
            return None
