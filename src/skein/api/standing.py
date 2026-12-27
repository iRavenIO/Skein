"""Where a run stands, as its journal has it: what a later job of a run in parts reads first."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from skein.api.fetching import refresh
from skein.api.results import Run
from skein.model.result import Failure
from skein.model.serialize import from_json
from skein.storage.journal import Journal, JournalError, branch_of

if TYPE_CHECKING:
    from skein.api.skein import Skein


def standing(sk: Skein, run_id: str) -> Run:
    """The run as its journal has it: over, with its exit status; else `paused` when a stop or a
    wait holds it, or `running` when no part has said how it ended. `invalid` when unknown."""
    folder = sk.runs_dir() / run_id
    with suppress(OSError, ValueError, JournalError):  # `resume` says what is wrong
        refresh(sk, run_id)
    records: Sequence[dict[str, object]] = []
    with suppress(OSError, ValueError, JournalError):
        records = list(Journal(folder / "journal.jsonl").read())
    if not records:
        if not (folder / "run.json").is_file():
            return sk._unknown(run_id)
        return Run(run_id, folder, "running", 0)
    last = records[-1]
    if last.get("type") != "run.finished":
        status = "paused" if last.get("type") == "run.paused" else "running"
        stop = last.get("stop")
        return Run(run_id, folder, status, 0, stopped=stop if isinstance(stop, dict) else None)
    failure = last.get("failure")
    return Run(
        run_id,
        folder,
        str(last["status"]),
        int(str(last["exit_status"])),
        failure=from_json(Failure, failure) if failure else None,
    )


def stands_past(run: Run, line: int) -> bool:
    """Whether the run has reached the stop at `line` and gone on: a pause says it did, or the
    line ended well, matched by its execution, and a later line of its scenario has started. A
    line that failed has no such end, so the run goes on to its own end."""
    if run.dir is None:
        return False
    records = list(Journal(run.dir / "journal.jsonl").read())
    if any(
        record["type"] == "run.paused" and record.get("stop", {}).get("line") == line
        for record in records
    ):
        return True
    executions = [
        record["execution"]
        for record in records
        if record["type"] == "line.started" and record["line"] == line
    ]
    return any(_went_on(records, execution) for execution in executions)


def _went_on(records: list[dict[str, Any]], execution: int) -> bool:
    at = next(
        number
        for number, record in enumerate(records)
        if record["type"] == "line.started" and record["execution"] == execution
    )
    branch = branch_of(records[at])
    depth, ended = 0, False  # of the calls below the line
    for record in records[at + 1 :]:
        if branch_of(record) != branch:
            continue
        kind = record["type"]
        if kind == "call":
            depth, ended = depth + 1, False
        elif kind == "return":
            depth -= 1
            if depth < 0:
                return False  # the scenario of the line is over, with no line after it
            ended = depth == 0 and not record.get("failed")
        elif depth == 0 and kind == "commit":
            ended = True
        elif depth == 0 and kind == "line.started":
            return ended
    return False
