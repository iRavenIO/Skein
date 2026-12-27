from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from skein.kinds.attempts import attempt_job, effective_retry, run_with_retries
from skein.model.definitions import RetryPolicy, StepDef
from skein.model.feature import Line, Location, RetrySpec, SubLines
from skein.model.job import StepJob
from skein.model.plan import BoundLine
from skein.model.result import Result

STEP = StepDef("s:step", "Then", "task", "step", codes={2: "special"})
LINE = BoundLine(
    Line("THEN", "THEN", "task", "step", None, SubLines(), (), Location("f", 3)),
    "s:step",
    ref_name="step",
)
JOB = StepJob(
    "run/1/run/1",
    "run",
    1,
    1,
    "run",
    "s:step",
    "hash",
    params={},
    inputs=[],
    error=None,
    drivers={},
    env={},
    secret_names=[],
    workdir="steps/0001-step/files",
    timeout_s=60,
    dry_run=False,
    options={"logdir": "steps/0001-step/attempt-1"},
)


@dataclass
class FakeRuntime:
    results: list[Result]
    step: StepDef = STEP
    jobs: list[StepJob] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def definition(self, line: BoundLine) -> StepDef:
        return self.step

    def run_job(self, job: StepJob) -> Result:
        self.jobs.append(job)
        return self.results.pop(0)

    def emit(self, event: str, **data: Any) -> bool:
        self.events.append((event, data))
        return True

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


ERROR = Result(1, reason="error", message="boom")


def run(rt: FakeRuntime, policy: RetryPolicy) -> Result:
    result, _ = run_with_retries(LINE, JOB, policy, rt)  # type: ignore[arg-type]
    return result


def test_retried_on_error_with_new_attempt_jobs() -> None:
    rt = FakeRuntime([ERROR, ERROR, Result(0)])
    assert run(rt, RetryPolicy(3, 2.0)).code == 0
    assert [job.attempt for job in rt.jobs] == [1, 2, 3]
    assert [job.job_id for job in rt.jobs][-1] == "run/1/run/3"
    assert rt.jobs[2].options["logdir"] == "steps/0001-step/attempt-3"
    assert [event for event, _ in rt.events] == ["step.retrying", "step.retrying"]


def test_not_retried_on_a_returned_failure_unless_asked() -> None:
    rt = FakeRuntime([Result.fail("no"), Result(0)])
    assert run(rt, RetryPolicy(3, 2.0)).code == 1
    assert len(rt.jobs) == 1
    rt = FakeRuntime([Result.fail("no"), Result(0)])
    assert run(rt, RetryPolicy(3, 2.0, retry_on=("failed",))).code == 0
    assert len(rt.jobs) == 2


def test_declared_codes_and_non_retryable_errors_are_not_retried() -> None:
    rt = FakeRuntime([Result(2)])
    assert run(rt, RetryPolicy(3, 2.0)).code == 2
    rt = FakeRuntime([Result(1, reason="error", retryable=False), Result(0)])
    assert run(rt, RetryPolicy(3, 2.0)).code == 1 and len(rt.jobs) == 1


def test_backoff_arithmetic_with_a_fake_clock() -> None:
    rt = FakeRuntime([ERROR] * 5 + [Result(0)])
    run(rt, RetryPolicy(6, 2.0, backoff=3.0, max_delay_s=30.0))
    assert rt.sleeps == [2.0, 6.0, 18.0, 30.0, 30.0]


def test_effective_retry() -> None:
    assert effective_retry(LINE, STEP).attempts == 3
    assert effective_retry(replace(LINE, safe=False), STEP).attempts == 1
    own = RetryPolicy(5, 1.0, retry_on=("failed",))
    assert effective_retry(LINE, replace(STEP, retry=own)) == own
    sublines = SubLines(retry=RetrySpec(4, timedelta(seconds=10)))
    line = replace(LINE, line=replace(LINE.line, sublines=sublines))
    policy = effective_retry(line, replace(STEP, retry=own))
    assert (policy.attempts, policy.delay_s, policy.backoff) == (4, 10.0, 1.0)
    assert policy.retry_on == ("failed",)


def test_not_safe_default_makes_one_attempt() -> None:
    rt = FakeRuntime([ERROR, Result(0)])
    assert run(rt, effective_retry(replace(LINE, safe=False), STEP)).code == 1
    assert len(rt.jobs) == 1


def test_attempt_job_without_logdir() -> None:
    job = attempt_job(replace(JOB, options={}), 2)
    assert job.job_id == "run/1/run/2" and job.attempt == 2 and "logdir" not in job.options


def test_a_backoff_that_overflows_gives_the_maximum_wait() -> None:
    rt = FakeRuntime([ERROR] * 1100 + [Result(0)])
    assert run(rt, RetryPolicy(1101, 1.0, backoff=2.0, max_delay_s=30.0)).code == 0
    assert rt.sleeps[-1] == 30.0
