"""`skein rerun --from`: the cut and the check of the lines before it (docs/21)."""

from __future__ import annotations

from typing import Any

from skein.model.feature import Location
from skein.model.plan import Plan, Problem
from skein.model.serialize import to_json
from skein.storage.journal import MAIN, branch_of

LINE_CHANGED = "P035"
STARTS = ("line.started", "branch.started")


class RerunError(ValueError):
    """The run cannot be rerun from that line; the message says why."""


def cut_index(records: list[dict[str, Any]], line: int) -> int | None:
    """The index of the record that starts the first execution of `line`, or None. The `RUN`
    line of a parallel scenario starts with its branch."""
    return next(
        (
            i
            for i, record in enumerate(records)
            if record.get("type") in STARTS and record.get("line") == line
        ),
        None,
    )


def in_parallel(records: list[dict[str, Any]], cut: int) -> bool:
    """Whether the line at the cut ran on a branch: in a parallel scenario or in a pass of an
    outline with `IN PARALLEL`. The records before it then belong to several branches."""
    record = records[cut]
    return str(record.get("caller", branch_of(record))) != MAIN


def first_execution(records: list[dict[str, Any]], cut: int) -> int:
    """The number of the first execution after the cut. An engine that was killed when the
    branch of the cut had just started left none: then it is the number after the last one."""
    started = [
        (i, int(r["execution"])) for i, r in enumerate(records) if r.get("type") == "line.started"
    ]
    after = (number for i, number in started if i >= cut)
    return next(after, max((number for _, number in started), default=0) + 1)


def old_line_hashes(plan_json: dict[str, Any]) -> dict[int, str] | None:
    """Line number -> line hash of an old run's `plan.json`; None for a plan written
    before 0.3.0, which has no line hashes."""
    found: dict[int, str] = {}
    for line in plan_json.get("lines", []):
        value = line.get("line_hash")
        if not value:
            return None
        found[int(line["line"]["location"]["line"])] = str(value)
    return found | _marks(plan_json.get("feature", {}).get("scenarios", []))


def _marks(scenarios: list[dict[str, Any]]) -> dict[int, str]:
    """The lines around a call of a scenario with `ONCE`, which the engine adds: the `ONCE` line
    and the title. A run journals them as other lines, but no plan lists them."""
    found: dict[int, str] = {}
    for scenario in scenarios:
        once = scenario.get("once")
        if once is not None:
            found[int(scenario["location"]["line"])] = scenario["name"]
            found[int(once["location"]["line"])] = f"{scenario['name']}: {once['text']}"
    return found


def check_prefix(
    records: list[dict[str, Any]], old: dict[int, str], new: Plan, run_id: str
) -> Problem | None:
    """`P035` for the first line started before the cut that is not in the new plan at the
    same line number with the same line hash."""
    current = {line.line.location.line: line.line_hash for line in new.lines}
    current |= _marks([to_json(scenario) for scenario in new.feature.scenarios])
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
