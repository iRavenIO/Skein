"""Built-in jobs that prepare a run: they work beside the engine, before the lines that need
them, and are not in the journal."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from skein.executors.local import LocalExecutor
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Executor, Handle
from skein.model.result import Result
from skein.sdk.contract import step_hash
from skein.sdk.step import Step
from skein.storage.store import DirectoryStore

TIMEOUT_S = 3600.0


class Beside:
    """Runs such jobs on this machine, each in a folder `<name>/<n>` of the run. `wait` waits
    for one, as an engine that holds a lock must."""

    def __init__(
        self,
        store: DirectoryStore,
        info: RunInfo,
        environment: Mapping[str, str],
        wait: Callable[[Executor, Handle], Result] | None = None,
    ) -> None:
        self.store, self.info, self.environment, self.wait = store, info, environment, wait
        self.count = 0

    def run(self, step_type: type[Step], name: str, params: dict[str, Any]) -> Result:
        folder = next_folder(self.store, name)
        executor = LocalExecutor()
        executor.run_store, executor.environment = self.store, self.environment
        executor.prepare(self.info)
        self.count += 1
        job = built_in_job(self.info.run_id, step_type, folder, self.count, params, TIMEOUT_S)
        job.options["store"] = {"url": self.store.url, "access": "direct"}
        handle = executor.submit(job)
        try:
            wait = self.wait
            result = wait(executor, handle) if wait is not None else executor.wait(handle)
        except BaseException:
            executor.cancel(handle)
            raise
        if result.code != 0:
            self.store.publish(folder)
        return result


def next_folder(store: DirectoryStore, name: str) -> str:
    number = 1
    while store.exists(f"{name}/{number}/job.json"):
        number += 1
    return f"{name}/{number}"


def built_in_job(
    run_id: str,
    step_type: type[Step],
    folder: str,
    number: int,
    params: dict[str, Any],
    timeout_s: float,
) -> StepJob:
    """A job of no line: its execution is 0."""
    step = step_type.to_def()
    return StepJob(
        job_id=f"{run_id}/0/run/{number}",
        run_id=run_id,
        execution=0,
        attempt=number,
        phase="run",
        step=step.id,
        step_hash=step_hash(step),
        params=params,
        inputs=[],
        error=None,
        drivers={},
        env={},
        secret_names=[],
        workdir=f"{folder}/files",
        timeout_s=timeout_s,
        dry_run=False,
        options={"logdir": folder, "settings": {}},  # beside the engine it is on no instance
    )
