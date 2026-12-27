"""`ONCE` in the worker (docs/20 · `ONCE`): the job of a line looks at the record of its key
before the step runs, and writes what became of it. The engine only gives the key."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

from skein.model.job import StepJob
from skein.model.result import Result
from skein.storage import once
from skein.storage.once_remote import Records, records_of
from skein.storage.store import RunStore
from skein.worker.cache import content_of

LEFT = "the record of ONCE is left as it is: another run may still work on it, or has changed it"


def applies(job: StepJob) -> bool:
    return (
        "once" in job.options
        and job.phase == "run"
        and not job.dry_run
        and not job.options["once"].get("look")
    )


def for_looking(job: StepJob, project: Path, store: RunStore) -> StepJob:
    """The job of a step under the `OTHERWISE` of a line with `ONCE`. It has the key of the line,
    as `ctx.once_key`, and leaves the record alone. Without a key the step runs all the same."""
    if not job.options.get("once", {}).get("look"):
        return job
    try:
        return with_key(job, project, store)
    except (OSError, ValueError, KeyError, TypeError):
        options = {name: value for name, value in job.options.items() if name != "once"}
        return dataclasses.replace(job, options=options)


def with_key(job: StepJob, project: Path, store: RunStore) -> StepJob:
    """The job with its whole key. The engine gives a value it knows; one that holds a file or a
    row of a file is read here, and a file counts by its content."""
    options: dict[str, Any] = dict(job.options["once"])
    if not options.get("hash"):
        value = content_of(options.pop("value", None), project, store)
        if isinstance(value, dict) and set(value) == {"$row"}:
            value = value["$row"]
        key = [*options["key"][:-1], once.value_text(value)]
        options |= {"key": key, "hash": once.key_hash(key)}
    return dataclasses.replace(job, options={**job.options, "once": options})


def run_once(
    job: StepJob,
    project: Path,
    store: RunStore,
    mask: Callable[[str], str],
    run: Callable[[StepJob], Result],
    warn: Callable[[str], None],
    outcome_unknown: Callable[[], bool] = lambda: False,
) -> Result:
    """Run the step unless its key was done before. `outcome_unknown` says, after a failure,
    whether the last call of a driver may have done its work all the same."""
    try:
        job = with_key(job, project, store)
        records = records_of(store)
        given = job.options["once"]
        record = once.OnceRecord(
            tuple(mask(part) for part in given["key"]),
            once.STARTED,
            job.run_id,
            job.attempt,
            job=job.job_id,
            hash=given["hash"],
        )
        before = records.start(record)
        if before is not None and before.state == once.DONE:
            return _recorded(job, records, before, store)
    except (OSError, ValueError, KeyError, TypeError) as error:
        return Result(1, reason="error", message=mask(str(error)), retryable=False)
    if before is not None and (before.run, before.attempt, before.job) != (
        job.run_id,
        job.attempt,
        job.job_id,
    ):
        ours = _of_line(before, job.job_id.rsplit("/", 2)[0] + "/")
        return _unknown(before, ours or _is_lost(before, records))
    result = run(job)
    if result.code == 1 and not given.get("safe", False) and outcome_unknown():
        # The record stays `started`: a later run stops there and does nothing twice.
        try:
            if not records.lose(record):
                warn(LEFT)
        except OSError as error:
            warn(f"the record of ONCE does not say that the answer was lost: {error}")
        return _lost(record, result)
    try:
        if result.code == 1 or result.pending:
            records.remove(record)
        elif not records.finish(record, result.outputs, store):
            warn(LEFT)
    except (OSError, ValueError) as error:
        # The work is done. The record stays `started`, so that nothing does it again unseen.
        warn(f"the record of ONCE could not be written: {error}")
    return result


def _advice(record: once.OnceRecord) -> str:
    return (
        "and it is not known whether it happened; when it did not, or when it may happen "
        f"again: skein once forget {record.hash[:12]}"
    )


def _of_line(record: once.OnceRecord, line: str) -> bool:
    """Whether a job of this line wrote it. `line` is how the ids of its jobs begin."""
    return record.job.startswith(line)


def _is_lost(record: once.OnceRecord, records: Records) -> bool:
    """Whether nobody works on it any more: the record says so, or its run has ended. A job that
    was killed could not write it, and version 0.9 did not."""
    return record.lost or (record.state == once.STARTED and records.ended(record))


def _unknown(before: once.OnceRecord, lost: bool) -> Result:
    """There is a record of another job. Only when that one has ended is the answer lost; else it
    may be at work now, and who forgets its record does the thing twice."""
    short = before.hash[:12]
    at_work = (
        "and that run may still work on it; when that run is gone, say whether it happened, with "
        f"skein once done {short} or skein once forget {short}"
    )
    return Result(
        1,
        reason="interrupted",
        message=f"{' / '.join(before.key)} was started by the run {before.run} at {before.at}, "
        + (_advice(before) if lost else at_work),
        retryable=False,
        lost=lost,
    )


def _lost(record: once.OnceRecord, result: Result) -> Result:
    """The failure of a step whose last call got no answer."""
    return dataclasses.replace(
        result,
        reason="interrupted",
        message=f"{result.message or 'the step failed'} ({result.reason or 'failed'}); "
        f"{' / '.join(record.key)} was started, {_advice(record)}",
        retryable=False,
        driver_error=False,
        lost=True,
    )


def _recorded(job: StepJob, records: Records, record: once.OnceRecord, store: RunStore) -> Result:
    workdir = store.local_path(job.workdir)
    if workdir is None:
        raise ValueError("ONCE needs a local run store")
    try:
        outputs = records.outputs_of(record, workdir, job.workdir)
    except (OSError, KeyError) as error:
        raise ValueError(
            f"the outputs of {' / '.join(record.key)} are gone ({error}); to do it again: "
            f"skein once forget {record.hash[:12]}"
        ) from error
    return Result(0, outputs=outputs, once=True, skipped=record.skipped)


def is_record(job: StepJob) -> bool:
    return job.step == once.RECORD_ONCE_ID


def record_call(job: StepJob, project: Path, store: RunStore, mask: Callable[[str], str]) -> Result:
    """The jobs of a scenario with `ONCE` under its title: at the start of a call, at its end,
    and after a failure. `settle` and `free` come after the `OTHERWISE` of a line, or of a call
    that did not begin: the job has the key as the job of the line has it."""
    try:
        records = records_of(store)
        if job.params["action"] == "start":
            return _start_call(with_key(job, project, store), records, store, mask)
        if job.params["action"] in ("settle", "free", "lose"):
            done = _after_otherwise(with_key(job, project, store), records, store, mask)
            return Result(0, message=None if done else LEFT)
        hold = job.params["hold"]
        if job.params["action"] == "finish":
            record = once.OnceRecord(
                tuple(hold["key"]),
                once.DONE,
                job.run_id,
                1,
                job=hold["job"],
                named=hold["named"],
                hash=hold["hash"],
            )
            may = _of_call(hold)  # of its own call, so it waits as the owner does
            if not records.finish(record, job.params["outputs"], store, may, patient=True):
                return Result(0, message=LEFT)
        else:
            record = once.OnceRecord((), once.STARTED, job.run_id, 1, hash=hold["hash"])
            records.remove(record, _of_call(hold))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return Result(1, reason="error", message=mask(str(error)), retryable=False)
    return Result(0)


def _of_call(hold: dict[str, Any]) -> once.May:
    """Whether the record is of this call. A `rerun` did again what an earlier run has done, so it
    may write over a record that is `done`."""

    def may(now: once.OnceRecord | None) -> bool:
        again = bool(hold.get("rerun"))
        return now is None or now.job == hold["job"] or (again and now.state == once.DONE)

    return may


def _after_otherwise(
    job: StepJob, records: Records, store: RunStore, mask: Callable[[str], str]
) -> bool:
    """`settle`: the thing counts as done, with these outputs or as skipped. `free`: a later run
    does it again. `lose`: a later run finds a lost answer. What is done already stays as it is,
    and so does a record of another job that may still be at work: then the answer is False."""
    given, hold = job.options["once"], job.params["hold"]
    line = hold.get("line")

    def may(now: once.OnceRecord | None) -> bool:
        if now is None:
            return True
        ours = line is not None and _of_line(now, line)
        return now.state != once.DONE and (ours or _is_lost(now, records))

    record = once.OnceRecord(
        tuple(mask(part) for part in given["key"]),
        once.DONE,
        job.run_id,
        1,
        job=job.job_id,
        named=hold["named"],
        skipped=hold["skipped"],
        hash=given["hash"],
    )
    now = records.read(given["hash"])
    if now is not None and now.state == once.DONE:
        return True
    if job.params["action"] == "settle":
        return records.finish(record, job.params["outputs"], store, may)
    if now is None:
        return True
    if not may(now):
        return False
    if job.params["action"] == "lose":
        # It stays the record of the job that lost the answer.
        return now.lost or records.lose(now, lambda again: again == now)
    records.remove(now, lambda again: again == now)
    return True


def _start_call(
    job: StepJob, records: Records, store: RunStore, mask: Callable[[str], str]
) -> Result:
    given = job.options["once"]
    # The line that starts the call: every attempt of this job is the same call.
    call = f"{job.run_id}/{job.execution}"
    key = tuple(mask(part) for part in given["key"])
    record = once.OnceRecord(key, once.STARTED, job.run_id, 1, job=call, hash=given["hash"])
    before = records.start(record)
    if before is not None and before.state == once.DONE:
        found = _recorded(job, records, before, store)
        return Result(0, outputs={"outputs": found.outputs, "named": before.named}, once=True)
    if before is not None and before.job != call:
        return _unknown(before, _is_lost(before, records))
    return Result(0, outputs={"key": list(key), "hash": given["hash"], "job": call})
