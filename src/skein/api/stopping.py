"""Where a run stops (docs/21 · Stops): the stop that a text names, and the lines that a run
that stops or goes on can still execute. `skein.api.controls` offers these names too."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.api.fetching import flow_of, refresh
from skein.api.naming import now_at
from skein.model.controls import Stop
from skein.model.plan import Plan, Problem
from skein.planner.reach import reachable_lines
from skein.planner.stops import resolve_stop as resolve_plan_stop
from skein.storage.branches import read_branches
from skein.storage.journal import MAIN, Journal, branch_of

if TYPE_CHECKING:
    from skein.api.skein import Skein


def cut_line(stop: Stop | None, records: Sequence[dict[str, Any]] = ()) -> int | None:
    """The line of `--to` when the run pauses there and does not go on in this process. A
    line that ran before (in `records`) does not stop the run again."""
    if stop is None or stop.every or len(stop.lines) != 1:
        return None
    line = min(stop.lines)
    return None if line in {record.get("line") for record in records} else line


def reached_after(built: Plan, records: Sequence[dict[str, Any]], stop: Stop | None) -> set[int]:
    """The lines a resumed run can still execute: those after the last line that each branch
    started."""
    return reachable_lines(built, start_lines=open_lines(records), stop=cut_line(stop, records))


def open_lines(records: Sequence[dict[str, Any]], main: int | None = None) -> set[int] | None:
    """Where each branch that has not ended is: the last line it started, or the `RUN` line
    that started it. `main` replaces the line of the main branch (`rerun --from`). None when
    the main branch started no line."""
    last = {branch_of(r): int(r["line"]) for r in records if r.get("type") == "line.started"}
    if main is not None:
        last[MAIN] = main
    if MAIN not in last:
        return None
    branches = read_branches(records).values()
    return {last.get(b.id, b.line) for b in branches if b.ended is None}


def resolve_stop(
    sk: Skein,
    text: str,
    feature: str | Path | None = None,
    run_id: str | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[int, str | None] | Problem:
    """The line number and key a stop names (docs/21 · Stops), or the problem: against a
    flow file as it is now, or against the flow of a run with that run's inputs."""
    if run_id is not None:
        folder = sk.runs_dir() / run_id
        try:
            if not (folder / "journal.jsonl").is_file():
                refresh(sk, run_id)
            data = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            first = next(iter(Journal(folder / "journal.jsonl").read()), {})
        except (OSError, ValueError) as error:
            return Problem("R001", f"run {run_id} cannot be read: {error}")
        feature, inputs = now_at(flow_of(sk, data)), first.get("inputs", {})
        sk = sk.copy_of(data)
    if feature is None:
        raise ValueError("give a flow or a run id")
    planned = sk.plan(feature, inputs)
    if planned.plan is None:
        return planned.problems[0] if planned.problems else Problem("P005", "no plan")
    try:
        source = planned.path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        source = None
    return resolve_plan_stop(planned.plan, text, source)
