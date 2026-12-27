"""The wait kind: Wait lines."""

import dataclasses
from datetime import timedelta

from skein.kinds.attempts import (
    attempts,
    effective_retry,
    hooks,
    phase_job,
    retry_reasons,
    succeeded,
)
from skein.kinds.base import BaseKind, capabilities, failed
from skein.model.definitions import StepDef
from skein.model.events import STEP_AFTER, STEP_BEFORE
from skein.model.feature import Line
from skein.model.job import StepJob
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, Outcome, Result, WaitState
from skein.model.work import PauseUntil, RunJob, Work

CHECK_TIMEOUT_S = 60.0
CHECK_ERRORS = ("error", "timeout", "crashed")
MAX_CHECK_FAILURES = 3


class WaitKind(BaseKind):
    name = "wait"
    keywords = ("WAIT",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        for cap in capabilities(line, definition, plan):
            if not cap.safe:
                problems.append(
                    Problem(
                        "K005",
                        f"Wait capability {cap.name} is not safe to repeat",
                        line.location,
                        "Use read-only or idempotent capabilities.",
                    )
                )
        return problems

    def work(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
        """`begin` once, then a `check` job every poll until done or the deadline."""
        step = rt.definition(line)
        state = rt.resumed_wait()
        done = state is not None and state.begun and state.checks and not state.next_check
        if state is not None and done and state.failures == 0:
            # The last record is that of a check that completed, with nothing committed yet:
            # run that check again; its journaled result is replayed.
            state = dataclasses.replace(state, checks=state.checks - 1)
        if state is None:
            if not rt.emit(STEP_BEFORE, step=line.ref_name, line=line, at=frame):
                return Outcome.failed(Failure("vetoed", rt.veto_message))
            rt.begin_line(line, frame)
            if rt.dry_run:
                # A dry run treats every wait as done at once.
                result = rt.skip_dry(line, rt.dry_capabilities(line))
                rt.commit(frame, line, result)
                rt.emit(STEP_AFTER, step=line.ref_name, ok=True, line=line, at=frame)
                return Outcome.ok(result)
        base = rt.build_job(line, frame, phase="check")
        base = dataclasses.replace(base, timeout_s=step.check_timeout_s or CHECK_TIMEOUT_S)
        if state is None:
            # The deadline is the total time of the line, so it starts now and is journaled
            # before `begin` runs; a resumed wait goes on with this deadline.
            timeout = line.line.sublines.timeout
            seconds = timeout.total_seconds() if timeout else step.timeout_s or 3600.0
            state = WaitState(
                deadline=rt.now() + timedelta(seconds=seconds), begun="begin" not in step.methods
            )
            rt.wait_checked(state)
        if not state.begun:
            retry = effective_retry(dataclasses.replace(line, safe=True), step)
            result, job = yield from attempts(line, phase_job(base, "begin", 1), retry, rt)
            if result.code != 0:
                return (yield from self._failed(line, frame, job, result, rt))
            state = dataclasses.replace(state, begun=True)
            rt.wait_checked(state)
        poll = step.poll_s or 30.0
        while True:
            state = dataclasses.replace(state, checks=state.checks + 1)
            job = phase_job(base, "check", state.checks)
            result = yield RunJob(job)
            if result.code == 1 and not retry_reasons(result).isdisjoint(CHECK_ERRORS):
                state = dataclasses.replace(state, failures=state.failures + 1, next_check=None)
                if result.metrics:
                    rt.add_metrics(result.metrics)
                if not result.retryable or state.failures >= MAX_CHECK_FAILURES:
                    rt.wait_checked(state)
                    return (yield from self._failed(line, frame, job, result, rt))
            elif not result.pending:
                state = dataclasses.replace(state, failures=0, next_check=None)
                rt.wait_checked(state)
                return (yield from self._finished(line, frame, job, result, rt))
            else:
                state = dataclasses.replace(state, failures=0)
                if result.metrics:
                    rt.add_metrics(result.metrics)
            now = rt.now()
            if now >= state.deadline:
                rt.wait_checked(state)
                waited = Result(1, reason="timeout", message="the wait deadline passed")
                return (yield from self._failed(line, frame, job, waited, rt))
            next_check = min(now + timedelta(seconds=poll), state.deadline)
            state = dataclasses.replace(state, next_check=next_check)
            rt.wait_checked(state)
            if not (yield PauseUntil(next_check)):
                return Outcome.paused()

    def _finished(
        self, line: BoundLine, frame: FrameView, job: StepJob, result: Result, rt: Runtime
    ) -> Work[Outcome]:
        if not succeeded(result, rt.definition(line)):
            return (yield from self._failed(line, frame, job, result, rt))
        yield from hooks(line, job, result, rt)
        return self._decided(line, frame, result, rt)

    def _decided(self, line: BoundLine, frame: FrameView, result: Result, rt: Runtime) -> Outcome:
        capped = rt.cap_failure(frame, line, result)
        if capped is not None:
            return failed(line, frame, capped, rt)
        rt.commit(frame, line, result)
        rt.emit(STEP_AFTER, step=line.ref_name, ok=True, line=line, at=frame)
        return Outcome.ok(result)

    def _failed(
        self, line: BoundLine, frame: FrameView, job: StepJob, result: Result, rt: Runtime
    ) -> Work[Outcome]:
        answer = yield from hooks(line, job, result, rt)
        if answer.is_fallback:
            return self._decided(line, frame, answer, rt)
        failure = Failure.of(result, job.attempt)
        return failed(line, frame, failure, rt)
