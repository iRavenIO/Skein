"""Run step jobs in-process, for tests."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from skein.env.config import ExecutorInstance
from skein.env.masking import Masker
from skein.executors.base import BaseExecutor
from skein.model.job import StepJob
from skein.model.protocols import Handle
from skein.model.result import Result
from skein.sdk.driver import Driver
from skein.worker.execute import execute


@dataclass
class InlineHandle:
    job: StepJob
    started: float = field(default_factory=time.monotonic)
    done: threading.Event = field(default_factory=threading.Event)
    result: Result | None = None
    reported: Result | None = None
    persisted: bool = False

    @property
    def job_id(self) -> str:
        return self.job.job_id

    @property
    def locator(self) -> str | None:
        return None


class InlineExecutor(BaseExecutor):
    type_name = "inline"
    engine_environment = True
    # Steps share this process: its output, its environment and the driver objects of a test.
    max_jobs: int | None = 1

    def __init__(
        self,
        driver_objects: dict[str, Driver] | None = None,
        config: ExecutorInstance | None = None,
    ) -> None:
        super().__init__(config)
        self.driver_objects = driver_objects or {}
        self.offers = {"*"}
        self.handles: dict[str, InlineHandle] = {}

    def submit(self, job: StepJob) -> InlineHandle:
        if self.run is None or self.store is None:
            raise RuntimeError("prepare the executor before submitting a job")
        if job.run_id != self.run.run_id:
            raise ValueError("job belongs to another run")
        if job.job_id in self.handles:
            handle = self.handles[job.job_id]
            if handle.job != job:
                raise ValueError("job id was already submitted with different data")
            return handle
        self.write_job(job)
        handle = InlineHandle(job)
        self.handles[job.job_id] = handle
        saved = self.read_result(job)
        if saved is not None:
            handle.result = handle.reported = saved
            handle.persisted = True
            handle.done.set()
            return handle
        run, store = self.run, self.store
        names = [job.env.get(name, name) for name in job.secret_names]
        environment = dict(self.environment)
        masker = Masker(environment[name] for name in names if name in environment)

        def call() -> None:
            try:
                from pathlib import Path

                handle.result = execute(
                    job,
                    Path(run.project_root),
                    store,
                    self.driver_objects,
                    masker.mask,
                    environment,
                    masker.add,
                    None,  # no step class: the job says where the step is
                    masker.excerpt,
                )
            except BaseException as error:
                handle.result = Result(1, reason="error", message=str(error))
            finally:
                handle.done.set()

        # A Python thread cannot be killed safely. Only the result reported by wait is saved.
        threading.Thread(target=call, name=f"skein-{job.job_id}", daemon=True).start()
        return handle

    def _handle(self, handle: Handle) -> InlineHandle:
        if not isinstance(handle, InlineHandle) or self.handles.get(handle.job_id) is not handle:
            raise ValueError("handle does not belong to this inline executor")
        return handle

    def wait(self, handle: Handle) -> Result:
        active = self._handle(handle)
        if active.reported is None:
            remaining = max(0, active.job.timeout_s - (time.monotonic() - active.started))
            if active.done.wait(remaining):
                active.reported = active.result or Result(1, reason="crashed")
            else:
                active.reported = Result(1, reason="timeout", message="inline job timed out")
        if not active.persisted:
            self.write_result(active.job, active.reported)
            active.persisted = True
        return active.reported

    def wait_any(
        self, handles: Sequence[Handle], timeout_s: float | None = None
    ) -> tuple[Handle, Result] | None:
        """The jobs in the order they are given, so that a test gives the same run each time."""
        active = self._handle(handles[0])
        if timeout_s is not None and active.reported is None:
            left = active.job.timeout_s - (time.monotonic() - active.started)
            if timeout_s < left and not active.done.wait(timeout_s):
                return None
        return active, self.wait(active)

    def cancel(self, handle: Handle) -> None:
        active = self._handle(handle)
        if active.reported is None:
            active.reported = Result(1, reason="interrupted", message="inline job cancelled")
        self.wait(active)

    def check_secrets(self, names: Sequence[str]) -> list[str]:
        return self.absent_here(names)

    def find(self, job_id: str) -> InlineHandle | None:
        handle = self.handles.get(job_id)
        return handle if handle and not handle.done.is_set() and handle.reported is None else None

    def logs(self, handle: Handle) -> Iterator[str]:
        active = self._handle(handle)
        if self.store is None:
            return iter(())
        path = f"{self.job_dir(active.job)}/step.log"
        return (
            iter(self.store.read_bytes(path).decode(errors="replace").splitlines())
            if self.store.exists(path)
            else iter(())
        )
