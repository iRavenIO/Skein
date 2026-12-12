"""Copy the start of a run into a new run folder, for `skein rerun --from` (docs/21)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from skein.storage.layout import RunLayout
from skein.storage.store import RunStore


def copy_prefix(
    source: RunStore, target: RunStore, records: list[dict[str, Any]], cut: int
) -> None:
    """Write `records` (the journal before the cut) into `target`'s journal, with job ids
    in the new run's id, and copy what they refer to: the context snapshots of their frames
    (with the new run's id) and the `steps/<NNNN>-*/` folders of the executions before
    `cut` (hard links where the store allows, copies otherwise).
    `driver-state/` is not copied. The old run is only read."""
    old_root, new_root = source.local_path(""), target.local_path("")
    if old_root is None or new_root is None:
        raise OSError("rerun needs local run stores")
    old_layout, new_layout = RunLayout(old_root.name, source), RunLayout(new_root.name, target)
    text = "".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in records)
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
    steps = old_root / "steps"
    for folder in sorted(steps.iterdir()) if steps.is_dir() else []:
        number = folder.name.split("-", 1)[0]
        if folder.is_dir() and number.isdigit() and int(number) < cut:
            _link_tree(folder, new_root / "steps" / folder.name)


def _renamed(snapshot: bytes, run_id: str) -> bytes:
    """A context snapshot with the new run's id; nothing else changes."""
    data = json.loads(snapshot)
    if not isinstance(data, dict) or "run_id" not in data:
        return snapshot
    data["run_id"] = run_id
    return (json.dumps(data, ensure_ascii=False) + "\n").encode()


def _link_tree(source: Path, target: Path) -> None:
    for path in sorted(source.rglob("*")):
        destination = target / path.relative_to(source)
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, destination)
        except OSError:
            shutil.copy2(path, destination)
