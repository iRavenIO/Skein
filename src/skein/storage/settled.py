"""The failed lines of a run that their `OTHERWISE` settled (docs/11 · `run.json`)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

# Which OTHERWISE took a failure: that of the line, that of the RUN line whose call failed, or the
# one at the end of the scenario.
LINE, RUN_LINE, SCENARIO = "line", "run line", "scenario"

# The status of a line by how its OTHERWISE ended, as `skein show` has it.
WARNING = "OTHERWISE settled"  # how `warning` begins
STATES = {"passed": "otherwise", "skipped": "skipped", "failed": "failed"}


def add(settled: list[dict[str, Any]], record: Mapping[str, Any], flow: str) -> None:
    """Note a record `otherwise.finished`. The same line with the same failure and the same end,
    as in the passes of an outline, is one entry with a count."""
    if record["status"] == "failed":
        return
    failure = record["failure"]
    entry = {
        "flow": flow,
        "line": record["line"],
        "key": failure.get("step"),
        "level": record["level"],
        "reason": failure["reason"],
        "message": failure.get("message") or "",
        "step": record["step"],
        "status": STATES[record["status"]],
    }
    for known in settled:
        if entry.items() <= known.items():
            known["count"] += 1
            return
    settled.append({**entry, "count": 1})


def warning(settled: Iterable[Mapping[str, Any]]) -> list[str]:
    """The last line of the summary of a run, when there is something to say."""
    count, refused = _counts(settled)
    lines = f"failed line{'s' if count > 1 else ''}"
    return [f"{WARNING} {count} {lines}{refused}"] if count else []


def fact(settled: Iterable[Mapping[str, Any]]) -> list[str]:
    """The same in the result of a run that a person reads."""
    count, refused = _counts(settled)
    return [f"{count} settled by OTHERWISE{refused}"] if count else []


def _counts(settled: Iterable[Mapping[str, Any]]) -> tuple[int, str]:
    """How many there are, and how many of them a gate had refused: nothing was tried there."""
    found = list(settled)
    refused = sum(entry["count"] for entry in found if entry["reason"] == "vetoed")
    return sum(entry["count"] for entry in found), (
        f", {refused} of them refused by a gate" if refused else ""
    )
