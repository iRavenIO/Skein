"""Append to and read the run journal."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.storage.store import DirectoryStore, RunStore

RECORD_TYPES = frozenset(
    {
        "run.started",
        "line.started",
        "attempt.started",
        "attempt.finished",
        "hook.finished",
        "commit",
        "jump",
        "call",
        "return",
        "wait.checked",
        "watcher.failed",
        "run.paused",
        "run.resumed",
        "run.finished",
    }
)


class JournalError(OSError):
    """A record could not be read or durably written."""


class Journal:
    def __init__(self, path: str | Path, store: RunStore | None = None) -> None:
        given = Path(path)
        self.store = store or DirectoryStore(given.parent)
        self.path = str(path) if store is not None else given.name
        self.seq = 0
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
        if {"seq", "ts", "type"} & data.keys():
            raise ValueError("journal metadata fields cannot be overridden")
        try:
            record = {
                "seq": self.seq + 1,
                "ts": datetime.now(UTC).isoformat(),
                "type": type,
                **data,
            }
            encoded = (json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode()
            path = self.store.local_path(self.path)
            if path is None:
                raise OSError("V1 journals require a local run store")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a+b") as stream:
                # Remove an interrupted tail before adding a new complete record.
                stream.seek(0)
                existing = stream.read()
                if existing and not existing.endswith(b"\n"):
                    stream.truncate(existing.rfind(b"\n") + 1)
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            self.seq += 1
        except (OSError, TypeError, ValueError) as error:
            raise JournalError(f"cannot append journal record: {error}") from error
