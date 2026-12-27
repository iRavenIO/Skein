"""Append to and read the run journal."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.model.stores import StoreError
from skein.storage.mirror import MirroredStore
from skein.storage.segments import JournalError, JournalTaken, Segments
from skein.storage.store import DirectoryStore, RunStore

__all__ = ["MAIN", "RECORD_TYPES", "Journal", "JournalError", "JournalTaken", "branch_of"]

RECORD_TYPES = frozenset(
    {
        "run.started",
        "line.started",
        "attempt.started",
        "attempt.finished",
        "hook.finished",
        "otherwise.started",
        "otherwise.finished",
        "branch.started",
        "branch.finished",
        "join",
        "commit",
        "jump",
        "call",
        "return",
        "wait.checked",
        "watcher.failed",
        "service.started",
        "service.ended",
        "run.paused",
        "run.resumed",
        "run.finished",
    }
)


MAIN = "root"  # the branch of a run that asks for nothing parallel


def branch_of(record: Mapping[str, Any]) -> str:
    """The branch a record belongs to. Skein 0.4.0 and older had one, and did not write it."""
    return str(record.get("branch", MAIN))


class Journal:
    """The journal of a run. With a remote side, the records also go there in segments: `sync`
    puts those that are not there yet."""

    def __init__(self, path: str | Path, store: RunStore | None = None) -> None:
        given = Path(path)
        self.store = store or DirectoryStore(given.parent)
        self.path = str(path) if store is not None else given.name
        self.seq = 0
        self._segments = (
            Segments(self.store.remote, self.store.root.name)
            if isinstance(self.store, MirroredStore)
            else None
        )
        self._segment: int | None = None  # the last one in the store; None: not looked yet
        self._pending: list[bytes] = []
        self.branch = MAIN  # what the next records belong to
        for record in self.read():
            self.seq = record["seq"]

    def read(self) -> Iterator[dict[str, Any]]:
        if not self.store.exists(self.path):
            return
        try:
            data = self.store.read_bytes(self.path)
            # A crash can leave an incomplete final record without a newline.
            for expected, line in enumerate(data.split(b"\n")[:-1], 1):
                record = json.loads(line)
                if not isinstance(record, dict) or record.get("seq") != expected:
                    raise ValueError(f"invalid journal sequence at record {expected}")
                if record.get("type") not in RECORD_TYPES or "ts" not in record:
                    raise ValueError(f"invalid journal record {expected}")
                yield record
        except (OSError, ValueError) as error:
            raise JournalError(f"cannot read journal: {error}") from error

    def append(self, type: str, **data: Any) -> None:
        if type not in RECORD_TYPES:
            raise ValueError(f"unknown journal record type {type!r}")
        if {"seq", "ts", "type", "branch"} & data.keys():
            raise ValueError("journal metadata fields cannot be overridden")
        try:
            record = {
                "seq": self.seq + 1,
                "ts": datetime.now(UTC).isoformat(),
                "type": type,
                "branch": self.branch,
                **data,
            }
            encoded = (json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode()
            path = self.store.local_path(self.path)
            if path is None:
                raise OSError("the journal needs a run store with files on this machine")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a+b") as stream:
                # Remove an interrupted tail before adding a new complete record.
                size = stream.seek(0, os.SEEK_END)
                stream.seek(max(size - 1, 0))
                if size and stream.read(1) != b"\n":
                    stream.seek(0)
                    stream.truncate(stream.read().rfind(b"\n") + 1)
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            self.seq += 1
        except (OSError, TypeError, ValueError) as error:
            raise JournalError(f"cannot append journal record: {error}") from error
        if self._segments is not None and self._segment is not None:
            self._pending.append(encoded)

    def sync(self) -> None:
        """Put the records that are not in the store yet, as one segment. The engine acts on a
        record only after this (docs/09). Nothing to do for a folder."""
        if self._segments is None or (self._segment is not None and not self._pending):
            return
        try:
            if self._segment is None:
                self._segment, self._pending = self._not_sent(self._segments)
            if self._pending:
                self._segments.put(self._segment + 1, self._pending)
                self._segment += 1
                self._pending = []
        except StoreError as error:
            raise JournalError(f"cannot write the journal to the store: {error}") from error

    def _not_sent(self, segments: Segments) -> tuple[int, list[bytes]]:
        """The number of the last segment, and the local records after it."""
        lines = self._lines()
        last = segments.last()
        if last == 0:
            return 0, lines
        record = segments.last_record(last)
        seq = record["seq"]
        if seq > len(lines) or json.loads(lines[seq - 1]) != record:
            raise segments.taken(f"the store has a record {seq} that is not in {self._where()}")
        return last, lines[seq:]

    def _lines(self) -> list[bytes]:
        if not self.store.exists(self.path):
            return []
        return [line + b"\n" for line in self.store.read_bytes(self.path).split(b"\n")[:-1]]

    def _where(self) -> str:
        return str(self.store.local_path(self.path))

    def behind(self) -> int:
        """How many records the store has that are not here; less than 0 when it lacks some."""
        if self._segments is None:
            return 0
        try:
            last = self._segments.last()
            there = self._segments.last_record(last)["seq"] if last else 0
        except StoreError as error:
            raise JournalError(f"cannot read the journal from the store: {error}") from error
        return int(there) - self.seq

    def restore(self) -> None:
        """Make the local journal from the segments in the store, in their order."""
        if self._segments is None:
            raise JournalError("this run has no remote side to restore its journal from")
        try:
            last = self._segments.last()
            data = b"".join(self._segments.read(number) for number in range(1, last + 1))
        except StoreError as error:
            raise JournalError(f"cannot read the journal from the store: {error}") from error
        self.store.write_bytes(self.path, data)
        self._segment, self._pending, self.seq = last, [], 0
        for record in self.read():
            self.seq = record["seq"]
