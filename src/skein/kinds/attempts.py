"""The attempt loop of a step line, and its hook jobs."""

from __future__ import annotations

import dataclasses
from pathlib import PurePosixPath

from skein.kinds.base import drive
from skein.model.definitions import RetryPolicy, StepDef
from skein.model.job import StepJob
from skein.model.plan import BoundLine
from skein.model.protocols import Runtime
from skein.model.result import Result
from skein.model.work import RunJob, Sleep, Work

HOOK_TIMEOUT_S = 60.0
SAFE_DEFAULT = RetryPolicy(3, 2.0, 2.0, 60.0)
NOT_SAFE_DEFAULT = RetryPolicy(1, 2.0, 2.0, 60.0)


def effective_retry(line: BoundLine, step: StepDef) -> RetryPolicy:
    """The line's `Retry` sub-line, else the step's `retry`, else the default for its safety."""
    spec = line.line.sublines.retry
    if spec is not None:
        reasons = step.retry.retry_on if step.retry else SAFE_DEFAULT.retry_on
        seconds = spec.every.total_seconds()
        return RetryPolicy(spec.attempts, seconds, 1.0, max(seconds, 0.0), reasons)
    if step.retry is not None:
        return step.retry
    return SAFE_DEFAULT if line.safe else NOT_SAFE_DEFAULT


def reason_of(result: Result) -> str:
    return result.reason or "failed"


def retry_reasons(result: Result) -> set[str]:
    """What `retry_on` may name to have this failure tried again: a driver error is an
    `error` too, whatever its kind."""
    return {reason_of(result), "error"} if result.driver_error else {reason_of(result)}


def succeeded(result: Result, step: StepDef) -> bool:
    """Code 0 and declared codes 2-99 are outcomes, never retried."""
    return result.code == 0 or result.code in step.codes


def attempt_job(base: StepJob, attempt: int) -> StepJob:
    options = dict(base.options)
    if "logdir" in options:
        folder = f"attempt-{attempt}" if base.phase == "run" else f"{base.phase}-{attempt}"
        options["logdir"] = str(PurePosixPath(options["logdir"]).parent / folder)
    prefix = base.job_id.rsplit("/", 1)[0]
    return dataclasses.replace(base, job_id=f"{prefix}/{attempt}", attempt=attempt, options=options)


def phase_job(base: StepJob, phase: str, attempt: int) -> StepJob:
    """A `begin` or `check` job of a wait line, in its own `<phase>-<n>` folder."""
    options = dict(base.options)
    if "logdir" in options:
        options["logdir"] = str(PurePosixPath(options["logdir"]).parent / f"{phase}-{attempt}")
    prefix = base.job_id.rsplit("/", 2)[0]
    return dataclasses.replace(
        base,
        job_id=f"{prefix}/{phase}/{attempt}",
        attempt=attempt,
        phase=phase,
        options=options,
    )


def hook_job(job: StepJob, phase: str, error: dict[str, object] | None = None) -> StepJob:
    """A hook job of the same line: same parameters, its own folder, the hook timeout."""
    options = dict(job.options)
    if "logdir" in options:
        options["logdir"] = str(PurePosixPath(options["logdir"]).parent / phase)
    prefix = job.job_id.rsplit("/", 2)[0]
    return dataclasses.replace(
        job,
        job_id=f"{prefix}/{phase}/1",
        attempt=1,
        phase=phase,
        error=error,
        timeout_s=HOOK_TIMEOUT_S,
        options=options,
    )


def hooks(line: BoundLine, base_job: StepJob, result: Result, rt: Runtime) -> Work[Result]:
    """After the last attempt: `on_failure` if it failed, then `cleanup`. `base_job` is the
    last attempt. Returns the line's result: the given one, or the fallback that `on_failure`
    returned. No other result of a hook changes it."""
    step = rt.definition(line)
    phases = [] if succeeded(result, step) else ["on_failure"]
    phases.append("cleanup")
    for phase in phases:
        if phase not in step.methods:
            continue
        error = None
        if phase == "on_failure":
            error = {
                "reason": reason_of(result),
                "message": result.message or "",
                "code": result.code,
                "attempt": base_job.attempt,
            }
        outcome = yield RunJob(hook_job(base_job, phase, error))
        if phase == "on_failure" and outcome.is_fallback:
            result = outcome
        if outcome.code != 0:
            rt.log(
                f"{phase} hook of line {line.line.location.line} failed: "
                f"{reason_of(outcome)}: {outcome.message or ''}"
            )
    return result


def attempts(
    line: BoundLine, base_job: StepJob, retry: RetryPolicy, rt: Runtime
) -> Work[tuple[Result, StepJob]]:
    """Run attempts until one succeeds or no retry is allowed. Returns the last result and job."""
    step = rt.definition(line)
    job = base_job
    attempt = base_job.attempt
    while True:
        result: Result = yield RunJob(job)
        if succeeded(result, step) and not result.pending:
            return result, job
        if result.metrics and step.keyword != "Watch":
            # A failed attempt commits nothing, but what it spent still counts.
            rt.add_metrics(result.metrics)
        reason = reason_of(result)
        wanted = not retry_reasons(result).isdisjoint(retry.retry_on)
        if attempt >= retry.attempts or not wanted or not result.retryable:
            return result, job
        try:
            delay = min(retry.delay_s * retry.backoff ** (attempt - 1), retry.max_delay_s)
        except OverflowError:
            delay = retry.max_delay_s
        rt.emit(
            "step.retrying",
            step=line.ref_name,
            attempt=attempt,
            reason=reason,
            delay_s=delay,
            line=line,
        )
        yield Sleep(delay)
        attempt += 1
        job = attempt_job(base_job, attempt)


def run_hooks(line: BoundLine, base_job: StepJob, result: Result, rt: Runtime) -> Result:
    """`hooks`, from start to end."""
    return drive(hooks(line, base_job, result, rt), rt)


def run_with_retries(
    line: BoundLine, base_job: StepJob, retry: RetryPolicy, rt: Runtime
) -> tuple[Result, StepJob]:
    """`attempts`, from start to end."""
    return drive(attempts(line, base_job, retry, rt), rt)
