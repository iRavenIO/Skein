"""`Executor.wait_any`: the first of several jobs that finished (docs/07)."""

import dataclasses
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from skein import Skein
from skein.executors.base import BaseExecutor
from skein.executors.inline import InlineExecutor
from skein.executors.local import LocalExecutor
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Handle
from skein.model.result import Result
from tests.unit.executors.test_local import prepared

STEPS = '''import time
from pathlib import Path

from skein import Result, then


@then("nap {seconds:float}", outputs={"slept": float})
def nap(ctx, seconds):
    """Sleep, and first wait while the test holds this job."""
    deadline = time.monotonic() + 30
    while Path(f"hold-{seconds}").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(seconds)
    return Result(0, outputs={"slept": seconds})
'''


@pytest.fixture
def job(tmp_path: Path) -> tuple[StepJob, RunInfo]:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/nap.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    runtime, job, executor = prepared(Skein(tmp_path), "nap 0.1")
    assert executor.run is not None
    return job, executor.run


def naps(base: StepJob, *seconds: float) -> Iterator[StepJob]:
    for number, length in enumerate(seconds, 1):
        folder = f"{base.workdir}-{number}"
        yield dataclasses.replace(
            base,
            job_id=f"{base.run_id}/{number}/run/1",
            execution=number,
            params={"seconds": length},
            workdir=folder,
            options={**base.options, "logdir": f"steps/{number}/attempt-1"},
        )


def order(executor: BaseExecutor, handles: list[Handle]) -> list[float]:
    found = []
    while handles:
        finished = executor.wait_any(handles, 30)
        assert finished is not None
        handle, result = finished
        handles = [other for other in handles if other is not handle]
        found.append(result.outputs["slept"])
    return found


def test_local_gives_the_first_that_finished(job: tuple[StepJob, RunInfo], tmp_path: Path) -> None:
    executor = LocalExecutor()
    executor.prepare(job[1])
    # A held job ends only when the test lets it go, so the speed of a start does not matter.
    holds = [tmp_path / "hold-0.2", tmp_path / "hold-0.3"]
    for hold in holds:
        hold.touch()
    handles: list[Handle] = [executor.submit(one) for one in naps(job[0], 0.3, 0.1, 0.2)]
    found = []
    while handles:
        finished = executor.wait_any(handles, 30)
        assert finished is not None
        handle, result = finished
        handles = [other for other in handles if other is not handle]
        found.append(result.outputs["slept"])
        if holds:
            holds.pop(0).unlink()
    assert found == [0.1, 0.2, 0.3]


def test_local_kills_a_job_over_its_timeout(job: tuple[StepJob, RunInfo]) -> None:
    executor = LocalExecutor()
    executor.prepare(job[1])
    slow, other = naps(job[0], 30.0, 30.0)
    handle = executor.submit(dataclasses.replace(slow, timeout_s=0.3))
    waiting = executor.submit(other)
    finished = executor.wait_any([waiting, handle], 20)
    executor.cancel(waiting)
    assert finished is not None
    assert finished[0] is handle
    assert finished[1].reason == "timeout"


def test_inline_gives_the_order_of_submission(job: tuple[StepJob, RunInfo]) -> None:
    executor = InlineExecutor()
    executor.prepare(job[1])
    handles = [executor.submit(one) for one in naps(job[0], 0.3, 0.1, 0.2)]
    assert order(executor, list(handles)) == [0.3, 0.1, 0.2]
    assert executor.max_jobs == 1


@pytest.mark.parametrize("kind", [LocalExecutor, InlineExecutor])
def test_nothing_finished_in_time(job: tuple[StepJob, RunInfo], kind: type[BaseExecutor]) -> None:
    executor = kind()
    executor.prepare(job[1])
    handle = executor.submit(next(naps(job[0], 60.0)))
    started = time.monotonic()
    assert executor.wait_any([handle], 0.2) is None
    assert time.monotonic() - started < 30
    executor.cancel(handle)


def test_an_executor_without_its_own_waits_for_the_first_handle() -> None:
    class Plain(BaseExecutor):
        def wait(self, handle: Handle) -> Result:
            return Result(0, message=handle.job_id)

    @dataclasses.dataclass
    class Job:
        job_id: str
        locator: str | None = None

    first = Job("a")
    assert Plain().wait_any([first, Job("b")]) == (first, Result(0, message="a"))
