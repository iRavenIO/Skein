"""Hashes of input files, remembered between runs (docs/05 · The result cache).

`<runs>/.cache/fingerprints.jsonl` has one line per file read: its absolute path, size,
modification time and SHA-256. A file whose size and time are unchanged is not read again.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from skein.storage.paths import folder_files

NAME = "fingerprints.jsonl"
MAX_LINES = 10_000
BLOCK = 1 << 20


class Fingerprints:
    def __init__(self, path: Path, rehash: bool = False) -> None:
        self.path = path
        self.rehash = rehash  # ignore what earlier runs remembered
        self._known: dict[str, tuple[int, int, str]] | None = None
        self._lines = 0

    def sha256_of(self, path: Path) -> str:
        """The SHA-256 of the file's bytes; the file is read only when it changed."""
        path = path.absolute()
        before = path.stat()
        known = self._load().get(str(path))
        if known is not None and known[:2] == (before.st_size, before.st_mtime_ns):
            return known[2]
        found = _read_hash(path)
        after = path.stat()
        # A file that changes while it is read is not remembered.
        if (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns):
            self._remember(str(path), after.st_size, after.st_mtime_ns, found)
        return found

    def _load(self) -> dict[str, tuple[int, int, str]]:
        if self._known is None:
            self._known = {} if self.rehash else self._read()
        return self._known

    def _read(self) -> dict[str, tuple[int, int, str]]:
        found: dict[str, tuple[int, int, str]] = {}
        with contextlib.suppress(OSError), self.path.open(encoding="utf-8") as stream:
            for line in stream:
                self._lines += 1
                # A line cut short by a crash is passed over.
                with contextlib.suppress(ValueError, KeyError, TypeError):
                    item = json.loads(line)
                    found[item["path"]] = (item["size"], item["mtime_ns"], item["sha256"])
        return found

    def _remember(self, path: str, size: int, mtime_ns: int, sha256: str) -> None:
        """Keep one hash. A cache folder that cannot be written costs time, not the run."""
        self._load()[path] = (size, mtime_ns, sha256)
        self._lines += 1
        with contextlib.suppress(OSError):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._lines > MAX_LINES and not self.rehash:
                self._compact()
                return
            # One write in append mode, so lines of parallel workers do not mix.
            handle = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try:
                os.write(handle, _line(path, size, mtime_ns, sha256))
            finally:
                os.close(handle)

    def _compact(self) -> None:
        """Write the last line of each file that still exists, at most half the limit."""
        known = self._load()
        kept = [(path, *item) for path, item in known.items() if os.path.exists(path)]
        kept = kept[-(MAX_LINES // 2) :]
        handle, temporary = tempfile.mkstemp(prefix=f".{NAME}.", dir=self.path.parent)
        try:
            with os.fdopen(handle, "wb") as out:
                out.writelines(_line(*item) for item in kept)
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._lines = len(kept)


def _line(path: str, size: int, mtime_ns: int, sha256: str) -> bytes:
    item = {"path": path, "size": size, "mtime_ns": mtime_ns, "sha256": sha256}
    return (json.dumps(item, ensure_ascii=False) + "\n").encode()


def _read_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


def stamp(path: Path) -> str:
    """What tells that a file, or a file of a folder, changed, without reading any."""
    if path.is_dir():
        return _digest([(name, stamp(path / name)) for name in folder_files(path)])
    found = path.stat()
    return f"{found.st_size}:{found.st_mtime_ns}"


def _digest(items: list[tuple[str, str]]) -> str:
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def _hash(path: Path, known: Fingerprints) -> str:
    """The hash of a file, or of the list of (relative path, hash) of a folder's files."""
    if path.is_dir():
        return _digest([(name, known.sha256_of(path / name)) for name in folder_files(path)])
    return known.sha256_of(path)


def fingerprint(path: Path, known: Fingerprints) -> dict[str, str]:
    """The two keys a file or folder value of a job carries: the hash, and the stamp it
    holds for."""
    before = stamp(path)
    return {"sha256": _hash(path, known), "stamp": before}


def content_hash(value: dict[str, Any], path: Path, known: Fingerprints) -> str:
    """The hash for a job's file or folder value: the one it carries, or a new one when it
    has none or the content changed since the run started."""
    if value.get("root") == "store":  # named by its content
        return str(value.get("$file") or value.get("$folder")).rpartition("/")[2]
    if isinstance(value.get("sha256"), str) and value.get("stamp") == stamp(path):
        return str(value["sha256"])
    return _hash(path, known)
