"""The run log: one JSONL file per run, written only by the engine (docs/17)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.storage.store import RunStore

LEVELS = ("debug", "info", "warning", "error")


class JsonlSink:
    """The default sink: one JSON object per line, appended and flushed per record."""

    def __init__(self, path: Path, settings: Any = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open("a", encoding="utf-8")

    def write(self, record: dict[str, Any]) -> None:
        self.stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        self.stream.flush()

    def close(self) -> None:
        if not self.stream.closed:
            self.stream.close()


def core_count(path: Path) -> int:
    """How many core records a log file holds: a resumed run goes on counting from there."""
    if not path.is_file():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("source") == "core":
            count += 1
    return count


class RunLog:
    """Core records of one run, and the records of each finished job, to one sink."""

    def __init__(
        self,
        sink: Any,
        run_id: str,
        mask: Callable[[Any], Any],
        level: str = "info",
        static: Mapping[str, str] | None = None,
        counted: int = 0,
        feature: str | None = None,
    ) -> None:
        self.sink, self.run_id, self.mask, self.feature = sink, run_id, mask, feature
        self.threshold = LEVELS.index(level) if level in LEVELS else LEVELS.index("info")
        self.static = dict(static or {})
        self.count = counted

    def _wanted(self, level: str) -> bool:
        return LEVELS.index(level) >= self.threshold if level in LEVELS else True

    def core(
        self,
        event: str,
        message: str = "",
        level: str = "info",
        context: Mapping[str, Any] | None = None,
        **fields: Any,
    ) -> None:
        """A record of the engine. `context` fills base fields (scenario, line, …)."""
        if not self._wanted(level):
            return
        self.count += 1
        record: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": level,
            "message": message,
            "source": "core",
            "event": event,
            "feature": self.feature,
            "run_id": self.run_id,
            "scenario": None,
            "frame": None,
            "line": None,
            "keyword": None,
            "step": None,
            "step_id": None,
            "execution": None,
            "attempt": None,
            "phase": None,
            "driver": None,
            "record_id": f"{self.run_id}/core/{self.count}",
            "fields": {**self.static, **fields},
        }
        record.update({k: v for k, v in (context or {}).items() if k in record and k != "fields"})
        self.sink.write(self.mask(record))

    def copy_job(self, store: RunStore, path: str) -> None:
        """Append the records of a finished job (its `step.jsonl`), in order."""
        if not store.exists(path):
            return
        for line in store.read_bytes(path).decode("utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            record["fields"] = {**self.static, **(record.get("fields") or {})}
            self.sink.write(self.mask(record))

    def close(self) -> None:
        self.sink.close()
