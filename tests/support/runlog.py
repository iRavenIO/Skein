"""Helpers for the run-log tests (Stage 12, T12.6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from skein.api import Run

BASE_FIELDS = {
    "ts", "level", "message", "source", "event", "feature", "run_id", "scenario", "frame",
    "line", "keyword", "step", "step_id", "execution", "attempt", "phase", "driver",
    "record_id", "fields",
}  # fmt: skip


def log_path(root: Path, run: Run, folder: str = "logs", feature: str = "test") -> Path:
    return root / folder / feature / f"{run.id}.jsonl"


def read_records(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def core_events(records: list[dict[str, Any]]) -> list[str]:
    return [r["event"] for r in records if r["source"] == "core" and r["event"] != "log"]
