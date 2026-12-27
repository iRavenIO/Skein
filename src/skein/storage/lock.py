"""Lock files: one engine per run, and the slots of `max_concurrent`."""

from __future__ import annotations

import fcntl
import os
from contextlib import suppress
from pathlib import Path
from types import TracebackType

from skein.storage.engine_lock import EngineLock, RunLocked
from skein.storage.layout import RunLayout
from skein.storage.mirror import MirroredStore

__all__ = ["RunLock", "RunLocked", "give_back", "take"]


def _holder(fd: int) -> str:
    """The message of a refused lock: the pid in the file when it is a valid number."""
    try:
        pid = int(os.pread(fd, 64, 0).decode("ascii").strip())
    except (OSError, ValueError):
        pid = 0
    if pid > 0:
        return f"run is locked by process {pid}"
    return "run is locked by another engine"


def take(path: Path) -> int:
    """Hold the lock file `path`; the process id is written in it. `RunLocked` when another
    process or thread holds it. The file of a process that is gone is taken over."""
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            try:
                fd = os.open(path, os.O_RDWR)
            except FileNotFoundError:
                continue
        held = False
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RunLocked(_holder(fd)) from error
            # A contender may have opened the inode just before its owner removed it.
            try:
                current = path.stat()
            except FileNotFoundError:
                continue
            if os.fstat(fd).st_ino != current.st_ino:
                continue
            os.lseek(fd, 0, os.SEEK_SET)
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode())
            os.fsync(fd)
            held = True
            return fd
        finally:
            if not held:
                os.close(fd)


def give_back(path: Path, fd: int) -> None:
    """Remove a lock file that `take` gave."""
    try:
        if path.exists() and path.stat().st_ino == os.fstat(fd).st_ino:
            path.unlink()
    finally:
        os.close(fd)


class RunLock:
    """The lock of a run: a file in its folder, and with a remote store an object there too."""

    def __init__(self, layout: RunLayout) -> None:
        store = layout.store
        assert store is not None
        self.path = store.local_path(layout.lock)
        self.fd: int | None = None
        self.engine = (
            EngineLock(store.remote, layout.run_id) if isinstance(store, MirroredStore) else None
        )

    def acquire(self) -> None:
        if self.fd is not None:
            raise RunLocked("this lock is already held")
        self.fd = take(self.path)
        if self.engine is not None:
            try:
                self.engine.acquire()
            except BaseException:
                self._leave()
                raise

    def renew(self) -> None:
        """Keep the lock in the store. The engine calls it more often than it is needed."""
        if self.engine is not None:
            self.engine.renew()

    def release(self) -> None:
        try:
            if self.engine is not None:
                with suppress(OSError):  # a lock that stays is taken over after a minute
                    self.engine.release()
        finally:
            self._leave()

    def _leave(self) -> None:
        if self.fd is not None:
            fd, self.fd = self.fd, None
            give_back(self.path, fd)

    def __enter__(self) -> RunLock:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()
