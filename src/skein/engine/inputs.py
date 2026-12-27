"""Whether the inputs of a run are the same at its end (docs/09 · Inputs stay unchanged)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from skein.model.origin import Origin, inside
from skein.registry.remote import Remote
from skein.storage.fingerprints import Fingerprints, stamp
from skein.storage.journal import Journal
from skein.storage.paths import folder_files
from skein.storage.store import RunStore

NAME = "inputs.json"


@dataclass(frozen=True)
class Change:
    """One input that is no longer what it was. `after` is the first job that ended after
    the last change: a hint, not a proof."""

    path: str
    what: str  # changed, added or removed
    after: str | None = None

    def to_json(self) -> dict[str, Any]:
        found = {"path": self.path, "change": self.what}
        return {**found, "after": self.after} if self.after else found


class Inputs:
    """The files, folders and URIs that a run was given, as they were at its start. A file of
    the project has its path in it, so a copy of the project has the file too."""

    def __init__(
        self,
        remote: Remote,
        known: Fingerprints,
        store: RunStore,
        root: Path,
        origin: Origin | None = None,
    ) -> None:
        self.remote, self.known, self.store = remote, known, store
        self.root, self.origin = root, origin
        self.start: dict[str, dict[str, Any]] = {}
        self.unread: list[str] = []  # what could not be compared at the end

    def begin(self) -> None:
        """Take the fingerprints, or read those of the run that goes on."""
        kept: dict[str, Any] = {}
        if self.store.exists(NAME):
            kept = json.loads(self.store.read_bytes(NAME))
        self.start = dict(kept)
        for path in self.remote.paths:
            name = inside(path, self.root) or str(path)
            # Skein 0.8.1 and older wrote the absolute path of every file.
            if name not in self.start and str(path) not in self.start and path.exists():
                self.start[name] = {"stamp": stamp(path), "files": self._files(path)}
        for uri, value in self.remote.fingerprints.items():
            self.start.setdefault(uri, {"fingerprint": value})
        if self.start != kept:
            text = json.dumps(self.start, ensure_ascii=False, indent=2) + "\n"
            self.store.write_bytes(NAME, text.encode())

    def _files(self, path: Path) -> dict[str, str]:
        """The hash of each file of a folder by its relative path; of a file, by an empty name."""
        if path.is_dir():
            return {name: self.known.sha256_of(path / name) for name in folder_files(path)}
        return {"": self.known.sha256_of(path)}

    def changes(self, journal: Journal) -> list[Change]:
        found: list[tuple[str, str, int | None]] = []
        self.unread = []
        for name, was in self.start.items():
            try:
                if "fingerprint" in was:
                    if self.remote.again(name) != was["fingerprint"]:
                        found.append((name, "changed", None))
                else:
                    path = self._at(name)
                    if self.origin is not None and not path.exists():
                        self.unread.append(f"{name} is not here: the run started elsewhere")
                        continue
                    found += self._compare(path, was)
            except (OSError, ValueError) as error:
                self.unread.append(f"{name} could not be compared with the start: {error}")
        if not found:
            return []
        ended = _ended(journal)
        return [Change(name, what, _first(ended, at)) for name, what, at in found]

    def _at(self, name: str) -> Path:
        """Where the input is on this machine."""
        path = Path(name)
        if self.origin is not None and path.is_relative_to(self.origin.project):
            path = path.relative_to(self.origin.project)
        return path if path.is_absolute() else self.root / path

    def _compare(self, path: Path, was: dict[str, Any]) -> list[tuple[str, str, int | None]]:
        if not path.exists():
            return [(str(path), "removed", None)]
        if stamp(path) == was["stamp"]:
            return []
        before, now = was["files"], self._files(path)
        found: list[tuple[str, str, int | None]] = []
        for name in sorted({*before, *now}):
            file = path / name if name else path
            if name not in now:
                found.append((str(file), "removed", None))
            elif before.get(name) != now[name]:
                what = "changed" if name in before else "added"
                found.append((str(file), what, file.stat().st_mtime_ns))
        return found


def _ended(journal: Journal) -> list[tuple[int, str]]:
    """When each job ended, and its line, in the order of the journal."""
    lines: dict[str, str] = {}
    found = []
    for record in journal.read():
        if record["type"] == "attempt.started":
            lines[record["job_id"]] = _line(record["job"])
        elif record["type"] in ("attempt.finished", "hook.finished"):
            at = datetime.fromisoformat(record["ts"]).timestamp()
            job = record["job_id"]
            found.append((int(at * 1_000_000_000), lines.get(job, job)))
    return found


def _line(job: dict[str, Any]) -> str:
    name, line = job["step"].rsplit(":", 1)[-1], job.get("log_context", {}).get("line")
    return f"{name}, line {line}" if line else str(name)


def _first(ended: list[tuple[int, str]], at: int | None) -> str | None:
    if at is None:
        return None
    return next((job for when, job in ended if when >= at), None)


def message(changes: list[Change], root: Path) -> str:
    """The changed inputs, for people."""
    parts = []
    for change in changes:
        try:
            name = str(Path(change.path).relative_to(root))
        except ValueError:
            name = change.path
        hint = f" (the first job to end after that: {change.after})" if change.after else ""
        parts.append(f"{name} was {change.what}{hint}")
    return "an input is not what it was when the run started: " + "; ".join(parts)
