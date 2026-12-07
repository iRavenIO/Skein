"""The RunStore interface and the directory store."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol


class RunStore(Protocol):
    def read_bytes(self, path: str) -> bytes: ...
    def write_bytes(self, path: str, data: bytes) -> None: ...
    def exists(self, path: str) -> bool: ...
    def list(self, prefix: str) -> list[str]: ...
    def local_path(self, path: str) -> Path | None: ...
    def fetch(self, paths: Iterable[str], to_dir: Path) -> None: ...
    def push(self, from_dir: Path, prefix: str) -> None: ...


class DirectoryStore:
    """One run directory, with atomic writes and root-relative paths."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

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


def open_store(url: str, run_id: str) -> DirectoryStore:
    if not url.startswith("file://") or not url[7:]:
        raise ValueError("V1 supports file:// run stores only")
    if not run_id or Path(run_id).name != run_id or run_id in (".", ".."):
        raise ValueError("run id must be one directory name")
    return DirectoryStore(Path(url[7:]) / run_id)
