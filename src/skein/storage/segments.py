"""The journal of a run on the remote side: `<run id>/journal/<8 digits>.jsonl` (docs/09)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from skein.model.stores import RemoteRoot

FOLDER = "journal"
_NAME = re.compile(r"(\d{8})\.jsonl")


class JournalError(OSError):
    """A record could not be read or durably written."""


class JournalTaken(JournalError):
    """Another engine went on with this run."""


class Segments:
    """The parts of one journal, numbered from 1. Each is written once and never changed."""

    def __init__(self, remote: RemoteRoot, run_id: str) -> None:
        self.remote, self.run_id = remote, run_id

    def key(self, number: int) -> str:
        return f"{self.run_id}/{FOLDER}/{number:08d}.jsonl"

    def last(self) -> int:
        """The number of the newest segment, 0 when there is none. A missing one before it is an
        error."""
        start = f"{self.run_id}/{FOLDER}/"
        names = (_NAME.fullmatch(key.removeprefix(start)) for key in self.remote.list(start))
        found = sorted(int(name[1]) for name in names if name is not None)
        for expected, number in enumerate(found, 1):
            if number != expected:
                raise JournalError(
                    f"the journal of {self.run_id} in the store has no segment {expected:08d}"
                )
        return len(found)

    def read(self, number: int) -> bytes:
        try:
            return self.remote.get(self.key(number))
        except KeyError:
            raise JournalError(
                f"the journal of {self.run_id} in the store has no segment {number:08d}"
            ) from None

    def last_record(self, number: int) -> dict[str, Any]:
        """The last record of a segment."""
        try:
            record = json.loads(self.read(number).rstrip(b"\n").rpartition(b"\n")[2])
            if not isinstance(record, dict) or not isinstance(record.get("seq"), int):
                raise ValueError("not a journal record")
        except ValueError as error:
            raise JournalError(f"segment {number:08d} cannot be read: {error}") from error
        return record

    def put(self, number: int, records: Sequence[bytes]) -> None:
        """Write a segment. `JournalTaken` when another engine wrote one with this number."""
        data = b"".join(records)
        if self.remote.put(self.key(number), data, if_absent=True):
            return
        # A put that was sent twice, because its first answer got lost, finds its own data.
        if self.read(number) != data:
            raise self.taken(f"it wrote segment {number:08d} of the journal")

    def taken(self, how: str) -> JournalTaken:
        return JournalTaken(
            f"another engine went on with run {self.run_id}: {how}. This engine stops and "
            "leaves the run to it"
        )
