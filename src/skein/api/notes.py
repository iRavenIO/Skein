"""The end of a run: what the API returns and what the summary says."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from skein.api.results import Run
from skein.engine.frames import RunState
from skein.engine.runtime import EngineRuntime
from skein.model.result import ERROR_LINES, Failure
from skein.storage.branches import branch_notes
from skein.storage.logs import Console, Ending
from skein.storage.settled import warning
from skein.storage.show import returned_lines


def notes(status: str, state: RunState, rt: EngineRuntime | None) -> list[str]:
    return [
        *_failure(status, state),
        *_failed_passes(status, state),
        *_driver_errors(rt),
        *(branch_notes(rt.journal.read()) if rt is not None and state.rounds else []),
        *returned_lines(state.returned),
    ]


def _failed_passes(status: str, state: RunState) -> list[str]:
    """The line of the summary for a run that passed with failed passes."""
    if status != "passed" or not state.failed_passes:
        return []
    where = f" (see {', '.join(state.rejected)})" if state.rejected else ""
    return [f"passed with {state.failed_passes} failed passes{where}"]


def _driver_errors(rt: EngineRuntime | None) -> list[str]:
    """How many lines passed although one of their driver calls failed."""
    count = int(rt.metrics.get(ERROR_LINES, 0)) if rt is not None else 0
    return [f"with driver errors: {count} line(s) that passed"] if count else []


def _failure(status: str, state: RunState) -> list[str]:
    """Why the run failed: a line that runs no job, such as `RUN`, has printed nothing."""
    if status != "failed" or state.failure is None:
        return []
    return [f"failure: {state.failure.reason}: {state.failure.message or ''}".rstrip(": ")]


def engine_failure(
    error: Exception, log: Path, mask: Callable[[str], str], console: Console | None
) -> Failure:
    """Why a run failed when the engine itself raised: a short reason and where the rest is.
    The console shows it."""
    # Masked before it is cut: a part of a secret is not found any more.
    said = (mask(str(error)).strip().splitlines() or [""])[0][:200]
    reason = mask(f"the engine failed: {type(error).__name__}: {said}; the traceback is in {log}")
    if console is not None:
        with suppress(Exception):
            console.engine(reason)
    return Failure("error", reason)


def ended(
    run_id: str,
    folder: Path,
    status: str,
    exit_status: int,
    state: RunState,
    rt: EngineRuntime | None,
    console: Console | None,
) -> Run:
    """The run that this engine ended, and its summary on the console."""
    run = Run(
        run_id,
        folder,
        status,
        exit_status,
        tuple(state.root.path),
        failure=state.failure,
        context=state.root,
        reason=state.skip_reason,
        log_file=rt.log_file if rt is not None else None,
        stopped=rt.stopped if rt is not None and status == "paused" else None,
        settled=state.settled,
    )
    if console is not None:
        console.ended(
            Ending(
                run_id,
                status,
                exit_status,
                run.path,
                len(run.executions),
                rt.retries if rt else 0,
                rt.metrics if rt else {},
                str(folder),
                [*(rt.warnings if rt else ()), *warning(state.settled)],
                state.skip_reason,
                rt.dry_skipped if rt and rt.dry_run else None,
                notes(status, state, rt),
            )
        )
    return run
