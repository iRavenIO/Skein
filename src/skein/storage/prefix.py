"""Copy the start of a run into a new run folder, for `skein rerun --from` (docs/21)."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from skein.storage.journal import Journal
from skein.storage.layout import RunLayout
from skein.storage.services import RECORDS
from skein.storage.store import DirectoryStore


def copy_prefix(
    source: DirectoryStore, target: DirectoryStore, records: list[dict[str, Any]], cut: int
) -> None:
    """Write `records` (the journal before the cut) into `target`'s journal, with job ids
    in the new run's id, and copy what they refer to: the context snapshots of their frames
    (with the new run's id) and the `steps/<NNNN>-*/` folders of the executions before
    `cut` (hard links where the store allows, copies otherwise).
    `driver-state/` and the services are not copied. The old run is only read."""
    old_root, new_root = source.root, target.root
    old_layout, new_layout = RunLayout(old_root.name, source), RunLayout(new_root.name, target)
    kept = [r for r in records if r.get("type") not in RECORDS]  # the new run starts its own
    kept = [{**r, "seq": number} for number, r in enumerate(kept, 1)]
    text = "".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in kept)
    # Job ids start with the run id; resume finds a line's results by the new run's id.
    text = text.replace(f'"{old_root.name}/', f'"{new_root.name}/')
    text = text.replace(f'"run_id": "{old_root.name}"', f'"run_id": "{new_root.name}"')
    target.write_bytes(new_layout.journal, text.encode())
    frames = {"root"} | {str(r["frame"]) for r in records if r.get("type") == "commit"}
    for frame in sorted(frames):
        path = old_layout.context_snapshot(frame)
        if source.exists(path):
            target.write_bytes(
                new_layout.context_snapshot(frame), _renamed(source.read_bytes(path), new_root.name)
            )
    # With branches, an execution before the cut can have attempts after it. Its line would
    # find their results.
    every = list(Journal(old_root / "journal.jsonl").read())
    later = _logdirs(every) - _logdirs(records)
    # The new run goes on with these executions in the same folder: it needs its own files.
    going_on = {
        int(str(r["job_id"]).rsplit("/", 3)[1]) for r in every[len(records) :] if r.get("job_id")
    }
    steps = old_root / "steps"
    for folder in sorted(steps.iterdir()) if steps.is_dir() else []:
        number = folder.name.split("-", 1)[0]
        if folder.is_dir() and number.isdigit() and int(number) < cut:
            _copy_tree(folder, new_root / "steps" / folder.name, link=int(number) not in going_on)
    for name in later:
        shutil.rmtree(new_root / name, ignore_errors=True)


def _logdirs(records: Iterable[dict[str, Any]]) -> set[str]:
    """The folders of the attempts that these records start, `steps/<NNNN>-<step>/<attempt>`."""
    options = [r["job"].get("options", {}) for r in records if r.get("type") == "attempt.started"]
    return {str(found["logdir"]) for found in options if found.get("logdir")}


def _renamed(snapshot: bytes, run_id: str) -> bytes:
    """A context snapshot with the new run's id; nothing else changes."""
    data = json.loads(snapshot)
    if not isinstance(data, dict) or "run_id" not in data:
        return snapshot
    data["run_id"] = run_id
    return (json.dumps(data, ensure_ascii=False) + "\n").encode()


def _copy_tree(source: Path, target: Path, link: bool) -> None:
    """The files of a folder, as hard links to the old ones when nothing writes to them."""
    for path in sorted(source.rglob("*")):
        destination = target / path.relative_to(source)
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            if not link:
                raise OSError
            os.link(path, destination)
        except OSError:
            shutil.copy2(path, destination)
