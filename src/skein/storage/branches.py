"""The branches of a run, read from its journal (docs/03 · Branches)."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from skein.storage.journal import MAIN, branch_of


@dataclass
class BranchTime:
    """One branch: which `RUN` line started it, and when it ran."""

    id: str
    caller: str = ""  # the branch of the RUN line; "" for the main one
    line: int = 0  # the RUN line
    scenario: str = ""
    number: int | None = None  # the pass of an outline; None for a parallel scenario
    status: str = "running"  # done or failed
    started: float = 0.0
    ended: float | None = None
    # The same two times on a clock that stands still while the run is paused.
    begin: float = 0.0
    end: float = 0.0

    @property
    def seconds(self) -> float:
        return max(self.end - self.begin, 0.0)


class BranchReader:
    """Follows the branches of a run through its journal, one record after the other."""

    def __init__(self) -> None:
        self.found: dict[str, BranchTime] = {}  # by id, in the order in which they started
        self._frames: dict[str, str] = {}  # the first frame of a pass
        self._at_line: dict[str, int] = {}  # the last line each branch started
        self.last = self.away = 0.0  # the time of the record before; how long it was paused

    def feed(self, record: Mapping[str, Any]) -> BranchTime | None:
        """Take in a record; the branch that ends with it."""
        kind, name, now = record["type"], branch_of(record), _time(record)
        found = self.found
        if kind == "run.resumed":
            self.away += max(now - self.last, 0.0)
        self.last = now
        if name == MAIN and MAIN not in found:
            found[MAIN] = BranchTime(MAIN, started=now, begin=now - self.away)
        if kind == "line.started":
            self._at_line[name] = record["line"]
        elif kind == "branch.started" or (kind == "call" and "caller" in record):
            caller = record["caller"]
            item = record.get("item")
            found[name] = BranchTime(
                name,
                caller,
                record.get("line") or self._at_line.get(caller, 0),
                record["scenario"],
                None if item is None else item + 1,
                started=now,
                begin=now - self.away,
            )
            self._frames[name] = record["frame"] if item is not None else ""
        elif kind == "return" and self._frames.get(name) == record["frame"]:
            return self._end(name, "failed" if record["failed"] else "done")
        elif kind == "branch.finished":
            return self._end(name, record["status"])
        elif kind == "run.finished":
            return self._end(MAIN, "failed" if record["status"] == "failed" else "done")
        return None

    def _end(self, name: str, status: str) -> BranchTime:
        branch = self.found[name]
        branch.status, branch.ended, branch.end = status, self.last, self.last - self.away
        return branch


def read_branches(records: Iterable[Mapping[str, Any]]) -> dict[str, BranchTime]:
    """The branches by id, in the order in which they started; the main one is first."""
    reader = BranchReader()
    for record in records:
        reader.feed(record)
    for branch in reader.found.values():
        if branch.ended is None:
            branch.end = reader.last - reader.away
    return reader.found


def inside(branch: str, outer: str) -> bool:
    """Whether a branch is `outer` or was started, over any number of others, from it."""
    return outer in (MAIN, branch) or branch.startswith(outer + "/")


def branch_span(trace_id: str, branch: str) -> str:
    """The span id of a branch in the trace of its run. Like that of a line, it follows from
    the trace, so it is the same after a resume."""
    return hashlib.sha256(f"{trace_id}/branch/{branch}".encode()).hexdigest()[:16]


def _time(record: Mapping[str, Any]) -> float:
    return datetime.fromisoformat(record["ts"]).timestamp()


def branch_notes(records: Iterable[Mapping[str, Any]]) -> list[str]:
    """The summary's lines about what ran at the same time: one per `RUN` line of an outline
    with `IN PARALLEL`, and one per run of a parallel scenario."""
    branches = [b for b in read_branches(records).values() if b.id != MAIN]
    notes = []
    groups: dict[str, list[BranchTime]] = {}
    for branch in branches:
        if branch.number is None:
            notes.append(
                f"parallel: {branch.scenario} (line {branch.line}) {branch.status} "
                f"in {branch.seconds:.1f} s"
            )
        else:
            groups.setdefault(branch.id.rsplit(":", 1)[0], []).append(branch)
    for passes in groups.values():
        first = passes[0]
        whole = max(b.end for b in passes) - min(b.begin for b in passes)
        saved = max(sum(b.seconds for b in passes) - whole, 0.0)
        notes.append(
            f"parallel: {first.scenario} (line {first.line}) {len(passes)} passes, at most "
            f"{_most(passes)} at once, {saved:.1f} s saved"
        )
    return notes


def _most(branches: list[BranchTime]) -> int:
    changes = []
    for branch in branches:
        end = branch.ended if branch.ended is not None else float("inf")
        changes += [(branch.started, 1), (end, -1)]
    now = most = 0
    for _, change in sorted(changes):
        now += change
        most = max(most, now)
    return most
