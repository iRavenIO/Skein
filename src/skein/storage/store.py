"""The RunStore interface and the directory store."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from skein.model.stores import RemoteRoot


class RunStore(Protocol):
    def read_bytes(self, path: str) -> bytes: ...
    def write_bytes(self, path: str, data: bytes) -> None: ...
    def exists(self, path: str) -> bool: ...
    def list(self, prefix: str) -> list[str]: ...
    def local_path(self, path: str) -> Path | None: ...
    def fetch(self, paths: Iterable[str], to_dir: Path) -> None: ...
    def push(self, from_dir: Path, prefix: str) -> None: ...
    def bring(self, paths: Iterable[str]) -> None:
        """Make local what is only on the remote side of the store."""
        ...

    def publish(self, path: str) -> None:
        """Send a file or folder that was written by its path to the remote side."""
        ...

    def forget_local(self, path: str) -> None:
        """Another machine wrote this path: the next reader takes it from the remote side."""
        ...

    def clone(self, path: Path, to: str) -> str | None:
        """A snapshot of the local file `path` at `to` in the store when it costs nothing
        (a copy-on-write clone); its store path, or None. Never a full copy."""
        ...


class DirectoryStore:
    """One run directory, with atomic writes and root-relative paths."""

    # The remote side of what all runs share, such as the records of ONCE; None: a folder.
    shared: RemoteRoot | None = None

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    @property
    def url(self) -> str:
        """The address of the store that this run is in."""
        return f"file://{self.root.parent}"

    def local_path(self, path: str) -> Path:
        relative = Path(path)
        target = (self.root / relative).resolve()
        if relative.is_absolute() or ".." in relative.parts or not target.is_relative_to(self.root):
            raise ValueError(f"run-store path must stay inside the run: {path!r}")
        return target

    def read_bytes(self, path: str) -> bytes:
        return self.local_path(path).read_bytes()

    def write_bytes(self, path: str, data: bytes) -> None:
        target = self.local_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def exists(self, path: str) -> bool:
        return self.local_path(path).exists()

    def list(self, prefix: str = "") -> list[str]:
        target = self.local_path(prefix)
        paths = [target] if target.is_file() else target.rglob("*")
        result = []
        for path in paths:
            if path.is_file():
                relative = str(path.relative_to(self.root))
                self.local_path(relative)
                result.append(relative)
        return sorted(result)

    def fetch(self, paths: Iterable[str], to_dir: Path) -> None:
        destination = DirectoryStore(to_dir)
        if destination.root == self.root:
            return
        for path in paths:
            source = self.local_path(path)
            files = self.list(path) if source.is_dir() else [path]
            for file in files:
                destination.write_bytes(file, self.read_bytes(file))

    def push(self, from_dir: Path, prefix: str = "") -> None:
        source = DirectoryStore(from_dir)
        destination = self.local_path(prefix)
        if source.root == destination:
            return
        # Copy through the store methods so containment and atomic writes apply.
        for file in source.list():
            self.write_bytes(str(Path(prefix) / file), source.read_bytes(file))

    def disconnect(self) -> None:
        """Nothing: a folder has no remote side."""

    def bring(self, paths: Iterable[str]) -> None:
        """Nothing: a folder has no remote side."""

    def publish(self, path: str) -> None:
        """Nothing: a folder has no remote side."""

    def forget_local(self, path: str) -> None:
        """Nothing: a folder has no remote side."""

    def clone(self, path: Path, to: str) -> str | None:
        target = self.local_path(to)
        if target.exists():
            # A clone made before the engine stopped, not yet in the journal: reuse it.
            return to
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "darwin":
                _clonefile(path, target)
            elif sys.platform.startswith("linux"):
                _ficlone(path, target)
            else:
                return None
        except OSError:
            target.unlink(missing_ok=True)
            return None
        return to


FICLONE = 0x40049409  # Linux ioctl: share the source's blocks (Btrfs, XFS)


def _ficlone(source: Path, target: Path) -> None:
    import fcntl

    with source.open("rb") as src, target.open("xb") as dst:
        fcntl.ioctl(dst.fileno(), FICLONE, src.fileno())


def _clonefile(source: Path, target: Path) -> None:
    """macOS `clonefile(2)` from libSystem (APFS)."""
    library = ctypes.CDLL(ctypes.util.find_library("System"), use_errno=True)
    clonefile = library.clonefile
    clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]
    if clonefile(os.fsencode(source), os.fsencode(target), 0) != 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number), str(source))


def is_folder(url: str) -> bool:
    """Whether the address of a store is that of a folder."""
    return url.startswith("file://")


def open_store(url: str, run_id: str) -> DirectoryStore:
    if not url.startswith("file://") or not url[7:]:
        raise ValueError(f"{url!r} is not the address of a folder (file://…)")
    return DirectoryStore(Path(url[7:]) / run_name(run_id))


def run_name(run_id: str) -> str:
    if not run_id or Path(run_id).name != run_id or run_id in (".", ".."):
        raise ValueError("run id must be one directory name")
    return run_id
