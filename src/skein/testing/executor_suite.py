"""`executor_contract`: what every executor must do (docs/07 · Executor packages)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from skein.executors.base import BaseExecutor
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Executor
from skein.model.serialize import to_json
from skein.model.settings import with_secrets
from skein.sdk.contract import step_hash
from skein.sdk.step import Step
from skein.sdk.stores import load_store, scheme_of
from skein.storage.journal import Journal
from skein.storage.layout import new_run_id
from skein.storage.mirror import MirroredStore, StoreSettings
from skein.storage.project_archive import lock_hash, send_archive
from skein.storage.store import DirectoryStore, is_folder, open_store
from skein.testing.jobs import Fail, Reveal, Sleep, Speak, Vanish

SECRET = "SKEIN_CONTRACT_SECRET"
ABSENT = "SKEIN_CONTRACT_NOT_DEFINED"
VALUE = "the-value-of-the-contract"
LONG_S = 600.0  # a job that does not end by itself in time


class _Bench:
    """One run without an engine: a store, a project, and executors that `make` gives."""

    def __init__(
        self,
        make: Callable[[], Executor],
        folder: Path,
        store_url: str | None,
        settings: Mapping[str, Any],
        secret_env: Mapping[str, str],
        secret: str,
    ) -> None:
        self.make, self.secret = make, secret
        self.project = folder / "project"
        self.project.mkdir()
        (self.project / "skein.toml").write_text("", encoding="utf-8")
        self.environment = {**os.environ, secret: os.environ.get(secret, VALUE)}
        self.environment.pop(ABSENT, None)
        self.run_id, self.count = new_run_id(), 0
        first = make()
        self.access = str(getattr(first, "access", "direct"))
        self.mode = str(getattr(first, "project", "mounted"))
        shared = self.access == "sync"
        url = store_url or (
            f"memory://contract-{uuid4().hex}" if shared else f"file://{folder / 'runs'}"
        )
        if shared and is_folder(url):
            raise ValueError("an executor with access sync needs a store_url that is no folder")
        self.store = self._store(url, folder, dict(settings), dict(secret_env))
        self.info = RunInfo(self.run_id, str(self.project), url, self._options(secret_env))
        self.snapshot = None
        if self.mode == "snapshot" and isinstance(self.store, MirroredStore):
            self.snapshot = send_archive(self.store.remote, self.project).key
        self.executor = self.start(first)

    def _store(
        self, url: str, folder: Path, settings: dict[str, Any], secret_env: dict[str, str]
    ) -> DirectoryStore:
        if is_folder(url):
            return open_store(url, self.run_id)
        plugin, reason = load_store(scheme_of(url))
        assert plugin is not None, reason
        remote = plugin.open(url, with_secrets(settings, secret_env, self.environment))
        local = folder / "runs" / self.run_id
        return MirroredStore(local, remote, url, StoreSettings(settings, secret_env))

    def _options(self, secret_env: Mapping[str, str]) -> dict[str, Any]:
        if not isinstance(self.store, MirroredStore):
            return {}
        env = self.store.worker_settings().env()
        return {"store_env": env, "store_secrets": list(secret_env.values())}

    def start(self, executor: Executor) -> Executor:
        """Prepare an executor as an engine does."""
        if isinstance(executor, BaseExecutor):
            executor.run_store = self.store
            executor.environment = self.environment
        executor.prepare(self.info)
        return executor

    def job(
        self, step: type[Step], timeout_s: float = LONG_S, secret: str | None = None, **params: Any
    ) -> StepJob:
        self.count += 1
        definition = step.to_def()
        folder = f"steps/{self.count:04}-{step.__name__.lower()}"
        names = [] if secret is None else [secret]
        self.store.write_bytes(f"{folder}/files/given.txt", b"given")
        return StepJob(
            job_id=f"{self.run_id}/{self.count}/run/1",
            run_id=self.run_id,
            execution=self.count,
            attempt=1,
            phase="run",
            step=definition.id,
            step_hash=step_hash(definition),
            params=params,
            inputs=[],
            error=None,
            drivers={},
            env={name: name for name in names},
            secret_names=names,
            workdir=f"{folder}/files",
            timeout_s=timeout_s,
            dry_run=False,
            options={
                "store": {"url": self.info.store_url, "access": self.access},
                "project": {
                    "mode": self.mode,
                    "snapshot": self.snapshot,
                    "lock_hash": lock_hash(self.project),
                },
                "frame": "main",
                "logdir": f"{folder}/attempt-1",
            },
        )

    def text(self, path: str) -> str:
        """A file of the run, also when a job elsewhere made it."""
        self.store.bring([path])
        return self.store.read_bytes(path).decode()


def executor_contract(
    make_executor: Callable[[], Executor],
    *,
    store_url: str | None = None,
    store_settings: Mapping[str, Any] | None = None,
    store_secrets: Mapping[str, str] | None = None,
    secret: str = SECRET,
    short_s: float = 3.0,
) -> type:
    """A test class for the executors that `make_executor` gives: each call a new one, configured
    in the same way and not prepared.

    `store_url` is a store that the workers reach; without one, a temporary folder for access
    `direct` and `memory://` for `sync`. `store_settings` and `store_secrets` (path of a setting
    -> variable with its value) open it. `secret` is a variable that is defined where the jobs
    run. `short_s` is the time limit of the job that exceeds it."""

    class Contract:
        @pytest.fixture
        def bench(self, tmp_path: Path) -> _Bench:
            return _Bench(
                make_executor,
                tmp_path,
                store_url,
                store_settings or {},
                store_secrets or {},
                secret,
            )

        def test_its_attributes(self) -> None:
            executor = make_executor()
            assert executor.name and all(isinstance(tag, str) for tag in executor.offers)
            assert executor.max_jobs is None or executor.max_jobs >= 1
            assert getattr(executor, "access", "direct") in ("direct", "sync")
            assert getattr(executor, "project", "mounted") in ("mounted", "image", "snapshot")

        def test_a_job_and_its_result(self, bench: _Bench) -> None:
            job = bench.job(Speak, text="hello from the job")
            handle = bench.executor.submit(job)
            assert handle.job_id == job.job_id
            assert handle.locator is None or isinstance(handle.locator, str)
            result = bench.executor.wait(handle)
            assert result.code == 0, result.message
            assert result.outputs["text"] == "hello from the job"
            assert result.outputs["read"] == "given"
            assert bench.executor.wait(handle) == result
            assert bench.text(f"{job.workdir}/made.txt") == "HELLO FROM THE JOB"
            folder = job.options["logdir"]
            assert '"code": 0' in bench.text(f"{folder}/result.json")

        def test_the_logs(self, bench: _Bench) -> None:
            handle = bench.executor.submit(bench.job(Speak, text="hello from the job"))
            bench.executor.wait(handle)
            assert any("hello from the job" in line for line in bench.executor.logs(handle))

        def test_a_job_that_was_submitted_before(self, bench: _Bench) -> None:
            job = bench.job(Speak, text="once")
            result = bench.executor.wait(bench.executor.submit(job))
            assert bench.executor.wait(bench.executor.submit(job)) == result

        def test_three_jobs(self, bench: _Bench) -> None:
            jobs = [bench.job(Speak, text=f"job {number}") for number in range(3)]
            handles = [bench.executor.submit(job) for job in jobs]
            found = {}
            while handles:
                got = bench.executor.wait_any(handles)
                assert got is not None
                handle, result = got
                handles = [item for item in handles if item.job_id != handle.job_id]
                found[handle.job_id] = result.outputs["text"]
            assert found == {job.job_id: job.params["text"] for job in jobs}

        def test_the_first_of_three_jobs(self, bench: _Bench) -> None:
            """Of an executor with its own `wait_any`, whose jobs run at the same time."""
            own = type(bench.executor).wait_any is not BaseExecutor.wait_any
            if not own or bench.executor.max_jobs in (1, 2):
                return
            slow = [bench.executor.submit(bench.job(Sleep, seconds=LONG_S)) for _ in range(2)]
            try:
                started = time.monotonic()
                assert bench.executor.wait_any(slow, 0.2) is None
                assert time.monotonic() - started < 30
                fast = bench.executor.submit(bench.job(Speak, text="fast"))
                got = bench.executor.wait_any([*slow, fast])
                assert got is not None and got[0].job_id == fast.job_id
            finally:
                for handle in slow:
                    bench.executor.cancel(handle)

        def test_a_job_that_fails(self, bench: _Bench) -> None:
            result = bench.executor.wait(bench.executor.submit(bench.job(Fail, message="too bad")))
            assert (result.code, result.message) == (1, "too bad")

        def test_a_job_that_ends_without_a_result(self, bench: _Bench) -> None:
            result = bench.executor.wait(bench.executor.submit(bench.job(Vanish)))
            assert (result.code, result.reason) == (1, "crashed")

        def test_a_job_that_takes_too_long(self, bench: _Bench) -> None:
            started = time.monotonic()
            job = bench.job(Sleep, seconds=LONG_S, timeout_s=short_s)
            result = bench.executor.wait(bench.executor.submit(job))
            assert (result.code, result.reason) == (1, "timeout")
            assert time.monotonic() - started < LONG_S / 2

        def test_a_job_that_is_cancelled(self, bench: _Bench) -> None:
            started = time.monotonic()
            handle = bench.executor.submit(bench.job(Sleep, seconds=LONG_S))
            bench.executor.cancel(handle)
            result = bench.executor.wait(handle)
            assert (result.code, result.reason) == (1, "interrupted")
            assert time.monotonic() - started < LONG_S / 2

        def test_a_job_is_found_again(self, bench: _Bench) -> None:
            """The engine stopped, and a new one asks a new executor."""
            job = bench.job(Sleep, seconds=8.0)
            handle = bench.executor.submit(job)
            journal = Journal("journal.jsonl", bench.store)
            journal.append(
                "attempt.started",
                job_id=job.job_id,
                executor=bench.executor.name,
                job=to_json(job),
                locator=handle.locator,
            )
            journal.sync()
            del bench.executor, handle
            again = bench.start(make_executor())
            found = again.find(job.job_id)
            assert found is not None and found.job_id == job.job_id
            result = again.wait(found)
            assert result.code == 0, result.message
            assert result.outputs == {"slept": 8.0}
            assert bench.start(make_executor()).find(f"{bench.run_id}/999/run/1") is None

        def test_a_secret_goes_by_its_name_only(self, bench: _Bench) -> None:
            value = bench.environment[secret]
            job = bench.job(Reveal, name=secret, secret=secret)
            handle = bench.executor.submit(job)
            result = bench.executor.wait(handle)
            assert result.code == 0, result.message
            assert result.outputs["length"] > 0 and result.outputs["others"] == 0
            lines = "\n".join(bench.executor.logs(handle))
            assert "value: ***." in lines and value not in lines
            if isinstance(bench.store, MirroredStore):
                bench.store.bring(["steps"])
            files = [path for path in bench.store.root.rglob("*") if path.is_file()]
            assert not [path for path in files if value.encode() in path.read_bytes()]

        def test_a_variable_that_the_job_does_not_name(self, bench: _Bench) -> None:
            job = bench.job(Reveal, name=secret)
            result = bench.executor.wait(bench.executor.submit(job))
            assert result.code == 0, result.message
            assert result.outputs["length"] == 0

        def test_which_secrets_are_missing(self, bench: _Bench) -> None:
            assert bench.executor.check_secrets([]) == []
            assert bench.executor.check_secrets([secret]) == []
            assert bench.executor.check_secrets([ABSENT, secret]) in ([ABSENT], [])

        def test_the_address_of_a_job(self, bench: _Bench) -> None:
            handle = bench.executor.submit(bench.job(Sleep, seconds=LONG_S))
            try:
                address = bench.executor.address(handle, 8080)
                assert address is None or (address.endswith(":8080") and len(address) > 5)
            finally:
                bench.executor.cancel(handle)

    Contract.__name__ = Contract.__qualname__ = "TestExecutorContract"
    return Contract
