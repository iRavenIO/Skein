"""Shared executor helpers."""

import json
import os
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from skein.env.config import ExecutorInstance
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Handle
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.storage.store import DirectoryStore, is_folder, open_store
from skein.worker.remote import needs_store


class BaseExecutor:
    type_name = ""
    # Tags this type acts on. A tag it offers but does not enforce is a promise by the
    # platform owner, and skein plan says so. The types of the core enforce nothing.
    enforces: frozenset[str] = frozenset()
    max_jobs: int | None = None  # how many jobs run at the same time; None: no limit here
    # Whether the jobs get their secrets from the environment of the engine. The planner then
    # finds a missing one itself; otherwise it asks `check_secrets`.
    engine_environment = False

    def __init__(self, config: ExecutorInstance | None = None) -> None:
        self.config = config or ExecutorInstance(self.type_name, self.type_name)
        self.name = self.config.name
        self.offers = set(self.config.offers)
        self.run: RunInfo | None = None
        self.store: DirectoryStore | None = None
        self.run_store: DirectoryStore | None = None  # the engine gives the store of its run
        # Where the values of a job's variables come from; the API sets the resolved env.
        self.environment: Mapping[str, str] = os.environ

    def prepare(self, run: RunInfo) -> None:
        self.run = run
        given = self.run_store
        if given is not None and given.root.name == run.run_id:
            self.store = given
            return
        if not is_folder(run.store_url):
            raise ValueError(f"the engine must give the run store of {run.store_url}")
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

    @property
    def access(self) -> str:
        """How the workers reach the run store: `direct` or `sync`."""
        return self.config.store

    @property
    def project(self) -> str:
        """How the workers get the project: `mounted`, `image` or `snapshot`."""
        return self.config.project

    def worker_command(
        self, job: StepJob, store_url: str | None = None, python: str = "python"
    ) -> list[str]:
        """The command of the worker of this job. `store_url` is the address where the worker
        is, when it differs from the engine's: a mounted folder."""
        if self.run is None:
            raise RuntimeError("prepare the executor before submitting a job")
        url = store_url or self.run.store_url
        if self.access == "sync" and is_folder(url):
            raise ValueError(f'executor {self.name}: store = "sync" cannot work with {url}')
        command = [python, "-m", "skein.worker", "--store", url, "--access", self.access]
        return [*command, "--job", f"{job.run_id}/{self.job_dir(job)}"]

    def _opens_store(self, job: StepJob) -> bool:
        return self.access == "sync" or needs_store(job)

    def worker_env(self, job: StepJob) -> dict[str, str]:
        """Variables with their values that the worker needs beside those of the job. No value
        is a secret."""
        found = self.run.options.get("store_env", {}) if self.run is not None else {}
        return dict(found) if self._opens_store(job) else {}

    def worker_secrets(self, job: StepJob) -> list[str]:
        """The names of the variables that must reach the worker and hold secrets: those of the
        job, and those of the store when the worker opens it."""
        names = [job.env.get(name, name) for name in job.secret_names]
        if self.run is not None and self._opens_store(job):
            names += self.run.options.get("store_secrets", [])
        return list(dict.fromkeys(names))

    def worker_variables(self, job: StepJob) -> list[str]:
        """The names of all variables whose values the worker needs, the secrets included."""
        return list(dict.fromkeys([*job.env.values(), *self.worker_secrets(job)]))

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

    def wait_any(
        self, handles: Sequence[Handle], timeout_s: float | None = None
    ) -> tuple[Handle, Result] | None:
        """The first job that finished, with its result, or None after the timeout. This one
        waits for the first handle, whatever the timeout: it is right for every executor, but
        an executor whose jobs run at the same time should have its own."""
        return handles[0], self.wait(handles[0])

    def logs(self, handle: Handle) -> Iterator[str]:
        return iter(())

    def cancel(self, handle: Handle) -> None:
        raise NotImplementedError

    def find(self, job_id: str) -> Handle | None:
        return None

    def check_secrets(self, names: Sequence[str]) -> list[str]:
        """The names not defined where the jobs run. This one knows of none that is missing."""
        return []

    def absent_here(self, names: Sequence[str]) -> list[str]:
        """The names that the environment of the engine does not have: the answer of
        `check_secrets` for a type that takes the values from there."""
        return [name for name in names if name not in self.environment]

    def address(self, handle: Handle, port: int) -> str | None:
        """Where other jobs reach this port of a job. Here: on the machine of the engine."""
        return f"127.0.0.1:{port}"
