"""Shared executor helpers."""

import json
import os
from collections.abc import Iterator, Mapping
from pathlib import Path

from skein.env.config import ExecutorInstance
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Handle
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.storage.store import DirectoryStore, open_store


class BaseExecutor:
    type_name = ""
    # Tags this type acts on. A tag it offers but does not enforce is a promise by the
    # platform owner, and skein plan says so. The V1 types enforce nothing.
    enforces: frozenset[str] = frozenset()

    def __init__(self, config: ExecutorInstance | None = None) -> None:
        self.config = config or ExecutorInstance(self.type_name, self.type_name)
        self.name = self.config.name
        self.offers = set(self.config.offers)
        self.run: RunInfo | None = None
        self.store: DirectoryStore | None = None
        # Where the values of a job's variables come from; the API sets the resolved env.
        self.environment: Mapping[str, str] = os.environ

    def prepare(self, run: RunInfo) -> None:
        self.run = run
        if not run.store_url.startswith("file://"):
            raise ValueError("V1 supports file:// run stores only")
        directory = Path(run.store_url.removeprefix("file://"))
        if not directory.is_absolute():
            directory = Path(run.project_root) / directory
        self.store = open_store(f"file://{directory}", run.run_id)

    def job_dir(self, job: StepJob) -> str:
        if "logdir" in job.options:
            return str(job.options["logdir"])
        parent = Path(job.workdir).parent
        phase = job.phase if job.phase in ("on_failure", "cleanup") else f"attempt-{job.attempt}"
        return str(parent / phase)

    def write_job(self, job: StepJob) -> None:
        if self.store is None:
            raise RuntimeError("prepare the executor before submitting a job")
        self.store.write_bytes(
            f"{self.job_dir(job)}/job.json",
            (json.dumps(to_json(job), ensure_ascii=False) + "\n").encode(),
        )

    def write_result(self, job: StepJob, result: Result) -> None:
        if self.store is None:
            raise RuntimeError("prepare the executor before writing a result")
        self.store.write_bytes(
            f"{self.job_dir(job)}/result.json",
            (json.dumps(to_json(result), ensure_ascii=False) + "\n").encode(),
        )

    def read_result(self, job: StepJob) -> Result | None:
        if self.store is None:
            raise RuntimeError("prepare the executor before reading a result")
        path = f"{self.job_dir(job)}/result.json"
        return (
            from_json(Result, json.loads(self.store.read_bytes(path)))
            if self.store.exists(path)
            else None
        )

    def submit(self, job: StepJob) -> Handle:
        raise NotImplementedError

    def wait(self, handle: Handle) -> Result:
        raise NotImplementedError

    def logs(self, handle: Handle) -> Iterator[str]:
        return iter(())

    def cancel(self, handle: Handle) -> None:
        raise NotImplementedError

    def find(self, job_id: str) -> Handle | None:
        return None
