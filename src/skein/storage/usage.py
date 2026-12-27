"""What the driver calls of a line or a run used, for `skein show` (docs/08 · Call records)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ERRORS = "driver_errors."


@dataclass
class Usage:
    calls: int = 0
    errors: dict[str, int] = field(default_factory=dict)  # kind -> count
    retries: int = 0
    input_tokens: int | None = None  # None: no driver told
    output_tokens: int | None = None

    @classmethod
    def of(cls, metrics: Iterable[Mapping[str, float]]) -> Usage:
        """The sum of the metrics of some jobs."""
        found = cls()
        for one in metrics:
            for name, value in one.items():
                count = int(value)
                if name == "driver_calls":
                    found.calls += count
                elif name == "driver_retries":
                    found.retries += count
                elif name.startswith(ERRORS):
                    kind = name.removeprefix(ERRORS)
                    found.errors[kind] = found.errors.get(kind, 0) + count
                elif name == "input_tokens":
                    found.input_tokens = (found.input_tokens or 0) + count
                elif name == "output_tokens":
                    found.output_tokens = (found.output_tokens or 0) + count
        return found

    def __bool__(self) -> bool:
        return bool(self.calls or self.errors)

    @property
    def error_text(self) -> str:
        return ", ".join(f"{kind} {count}" for kind, count in sorted(self.errors.items()))

    @property
    def token_text(self) -> str:
        if self.input_tokens is None and self.output_tokens is None:
            return ""
        return f"{self.input_tokens or 0} in, {self.output_tokens or 0} out"

    def cells(self) -> list[str]:
        """The columns calls, errors, retries and tokens of the table."""
        if not self:
            return ["-"] * 4
        return [str(self.calls), self.error_text or "0", str(self.retries), self.token_text or "-"]

    def line(self) -> str:
        parts = [f"{self.calls} calls", f"errors: {self.error_text or 'none'}"]
        parts.append(f"{self.retries} retries")
        if self.token_text:
            parts.append(f"tokens: {self.token_text}")
        return " · ".join(parts)

    def json(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "errors": self.errors,
            "retries": self.retries,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


def call_records(folder: Path, logdir: str | None) -> list[dict[str, Any]]:
    """The records in `calls.jsonl` of one job; a line cut short by a crash is left out."""
    if not logdir:
        return []
    try:
        lines = (folder / logdir / "calls.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        try:
            found.append(json.loads(line))
        except ValueError:
            continue
    return found
