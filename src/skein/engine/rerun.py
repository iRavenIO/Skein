"""`skein rerun --from`: the cut and the check of the lines before it (docs/21)."""

from __future__ import annotations

from typing import Any

from skein.model.feature import Location
from skein.model.plan import Plan, Problem

LINE_CHANGED = "P035"


class RerunError(ValueError):
    """The run cannot be rerun from that line; the message says why."""


def cut_index(records: list[dict[str, Any]], line: int) -> int | None:
    """The index of the record that starts the first execution of `line`, or None."""
    return next(
        (
            i
            for i, record in enumerate(records)
            if record.get("type") == "line.started" and record.get("line") == line
        ),
        None,
    )


def old_line_hashes(plan_json: dict[str, Any]) -> dict[int, str] | None:
    """Line number -> line hash of an old run's `plan.json`; None for a plan written
    before 0.3.0, which has no line hashes."""
    found: dict[int, str] = {}
    for line in plan_json.get("lines", []):
        value = line.get("line_hash")
        if not value:
            return None
        found[int(line["line"]["location"]["line"])] = str(value)
    return found


def check_prefix(
    records: list[dict[str, Any]], old: dict[int, str], new: Plan, run_id: str
) -> Problem | None:
    """`P035` for the first line started before the cut that is not in the new plan at the
    same line number with the same line hash."""
    current = {line.line.location.line: line.line_hash for line in new.lines}
    for record in records:
        if record.get("type") != "line.started":
            continue
        number = int(record["line"])
        if old.get(number) is None or current.get(number) != old[number]:
            return Problem(
                LINE_CHANGED,
                f"line {number} changed since run {run_id}; start a new run",
                Location(new.feature.location.file, number),
                "rerun --from reuses the results of the lines before the cut, so they must "
                "not change. Start a new run with skein run.",
            )
    return None
