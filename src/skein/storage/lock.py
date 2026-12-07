"""Allow one engine per run."""

from __future__ import annotations

import fcntl
import os
from types import TracebackType

from skein.storage.layout import RunLayout


class RunLocked(RuntimeError):
    """Another live process owns this run."""


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RunLock:
    def __init__(self, layout: RunLayout) -> None:
        assert layout.store is not None
        path = layout.store.local_path(layout.lock)
        if path is None:
            raise ValueError("V1 locks require a local run store")
        self.path = path
        self.fd: int | None = None

    def acquire(self) -> None:
        if self.fd is not None:
            raise RunLocked("this lock is already held")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            created = False
            try:
                fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
                created = True
            except FileExistsError:
                try:
                    fd = os.open(self.path, os.O_RDWR)
                except FileNotFoundError:
                    continue
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as error:
                    raise RunLocked("another engine holds the run lock") from error
                # A contender may have opened the inode just before its owner removed it.
                try:
                    current = self.path.stat()
                except FileNotFoundError:
                    continue
                if os.fstat(fd).st_ino != current.st_ino:
                    continue
                if not created:
                    raw = os.read(fd, 64).decode("ascii")
                    try:
                        pid = int(raw)
                    except ValueError as error:
                        raise RunLocked("run lock contains no valid process id") from error
                    if _alive(pid):
                        raise RunLocked(f"run is locked by process {pid}")
                os.lseek(fd, 0, os.SEEK_SET)
                os.ftruncate(fd, 0)
                os.write(fd, str(os.getpid()).encode())
                os.fsync(fd)
                self.fd = fd
                return
            finally:
                if self.fd != fd:
                    os.close(fd)

    def release(self) -> None:
        if self.fd is None:
            return
        fd, self.fd = self.fd, None
        try:
            if self.path.exists() and self.path.stat().st_ino == os.fstat(fd).st_ino:
                self.path.unlink()
        finally:
            os.close(fd)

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
