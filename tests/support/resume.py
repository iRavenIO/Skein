"""Stop a finished run's journal early, as if the engine had died there (Stage 11 tests)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from skein import Skein
from skein.storage.journal import Journal


def records(run: Any) -> list[dict[str, Any]]:
    return list(Journal(run.dir / "journal.jsonl").read())


def cut(run: Any, keep: int) -> list[dict[str, Any]]:
    """Keep the first `keep` records. Jobs that started later never ran: their folders go,
    and so does `run.json`'s final state (the engine died before writing it)."""
    every = records(run)
    for record in every[keep:]:
        if record["type"] == "attempt.started":
            shutil.rmtree(run.dir / record["job"]["options"]["logdir"], ignore_errors=True)
    (run.dir / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in every[:keep]))
    return every[:keep]


def resume(root: Path, run: Any, **options: Any) -> Any:
    return Skein(root, runs=run.dir.parent).resume(run.id, executor="inline", **options)


def allow_changed_inputs(root: Path) -> None:
    """The runs of this project keep their status when an input changes (docs/09): for a test
    of what a run reads after such a change."""
    file = root / "skein.toml"
    text = file.read_text() if file.exists() else ""
    if "[skein]\n" not in text:
        text = "[skein]\n\n" + text
    file.write_text(text.replace("[skein]\n", '[skein]\ninput_changed = "warn"\n', 1))
