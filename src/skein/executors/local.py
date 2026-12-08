"""Run each step job in a subprocess."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from skein.env.config import ExecutorInstance
from skein.executors.base import BaseExecutor
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Handle
from skein.model.result import Result
from skein.model.serialize import from_json
from skein.storage.journal import Journal

BASE_VARIABLES = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")
KILL_GRACE_S = 5.0


@dataclass
class LocalHandle:
    job: StepJob
    pid: int | None
    process: subprocess.Popen[bytes] | None = None
    started: float = field(default_factory=time.monotonic)
    log: IO[bytes] | None = None
    result: Result | None = None

    @property
    def job_id(self) -> str:
        return self.job.job_id

    @property
    def locator(self) -> str | None:
        return str(self.pid) if self.pid is not None else None


class LocalExecutor(BaseExecutor):
    type_name = "local"

    def __init__(self, config: ExecutorInstance | None = None) -> None:
        super().__init__(config)
        self.handles: dict[str, LocalHandle] = {}
        self.store_url = ""

    def prepare(self, run: RunInfo) -> None:
        super().prepare(run)
        assert self.store is not None
        self.store_url = f"file://{self.store.root.parent}"

    def base_env(self) -> dict[str, str]:
        env = {name: os.environ[name] for name in BASE_VARIABLES if name in os.environ}
        # The worker must import skein; the project root goes on sys.path in the worker.
        paths = [str(Path(__file__).resolve().parents[2])]
        if os.environ.get("PYTHONPATH"):
            paths.append(os.environ["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(paths)
        return env

    def submit(self, job: StepJob) -> LocalHandle:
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
        saved = self.read_result(job)
        if saved is not None:
            handle = LocalHandle(job, None, result=saved)
            self.handles[job.job_id] = handle
            return handle
        env = self.base_env()
        for variable in job.env.values():
            if variable in self.environment:
                env[variable] = self.environment[variable]
        log_path = self.store.local_path(f"{self.job_dir(job)}/step.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log = log_path.open("ab")
        command = [
            sys.executable,
            "-m",
            "skein.worker",
            job.job_id,
            "--project",
            self.run.project_root,
            "--store",
            self.store_url,
        ]
        process = subprocess.Popen(
            command,
            cwd=self.run.project_root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        handle = LocalHandle(job, process.pid, process, log=log)
        self.handles[job.job_id] = handle
        return handle

    def _handle(self, handle: Handle) -> LocalHandle:
        if not isinstance(handle, LocalHandle) or self.handles.get(handle.job_id) is not handle:
            raise ValueError("handle does not belong to this local executor")
        return handle

    def wait(self, handle: Handle) -> Result:
        active = self._handle(handle)
        if active.result is not None:
            return active.result
        remaining = active.job.timeout_s - (time.monotonic() - active.started)
        if not self._wait_for_exit(active, max(remaining, 0)):
            self._kill(active)
            return self._finish(
                active,
                Result(1, reason="timeout", message=f"killed after {active.job.timeout_s:g} s"),
            )
        try:
            saved = self.read_result(active.job)
        except (OSError, ValueError, TypeError):
            saved = None
        if saved is None:
            code = active.process.returncode if active.process else None
            saved = Result(
                1,
                reason="crashed",
                message=f"the worker ended with exit status {code} and wrote no result",
            )
            return self._finish(active, saved)
        active.result = saved
        self._close(active)
        return saved

    def cancel(self, handle: Handle) -> None:
        active = self._handle(handle)
        if active.result is None:
            self._kill(active)
            self._finish(active, Result(1, reason="interrupted", message="cancelled"))

    def logs(self, handle: Handle) -> Iterator[str]:
        active = self._handle(handle)
        if self.store is None:
            return iter(())
        path = f"{self.job_dir(active.job)}/step.log"
        if not self.store.exists(path):
            return iter(())
        return iter(self.store.read_bytes(path).decode(errors="replace").splitlines())

    def find(self, job_id: str) -> LocalHandle | None:
        """A job of this run whose worker process is still alive."""
        if job_id in self.handles:
            known = self.handles[job_id]
            return known if known.result is None else None
        if self.store is None or not self.store.exists("journal.jsonl"):
            return None
        record = None
        for entry in Journal("journal.jsonl", self.store).read():
            started = entry["type"] == "attempt.started" and entry.get("job_id") == job_id
            if started and (record is None or entry.get("locator") or not record.get("locator")):
                record = entry
        if record is None:
            return None
        pid = int(record["locator"]) if record.get("locator") else None
        if pid is None or not _alive(pid) or job_id not in _command_line(pid):
            # The engine may have died before it journaled the pid: look the worker up by
            # its job id, which is on its command line.
            pid = _worker_with(job_id, self.store_url)
            if pid is None:
                return None
        job = from_json(StepJob, record["job"])
        handle = LocalHandle(job, pid)
        self.handles[job_id] = handle
        return handle

    def _wait_for_exit(self, handle: LocalHandle, seconds: float) -> bool:
        if handle.process is not None:
            try:
                handle.process.wait(seconds)
            except subprocess.TimeoutExpired:
                return False
            return True
        deadline = time.monotonic() + seconds
        while handle.pid is not None and _alive(handle.pid):
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True

    def _kill(self, handle: LocalHandle) -> None:
        if handle.pid is None:
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(handle.pid, signal.SIGTERM)
        self._wait_for_exit(handle, KILL_GRACE_S)
        # The group can outlive its leader: a step may have started children.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(handle.pid, signal.SIGKILL)
        if handle.process is not None:
            with contextlib.suppress(subprocess.TimeoutExpired):
                handle.process.wait(KILL_GRACE_S)

    def _finish(self, handle: LocalHandle, result: Result) -> Result:
        self.write_result(handle.job, result)
        handle.result = result
        self._close(handle)
        return result

    def _close(self, handle: LocalHandle) -> None:
        if handle.log is not None:
            handle.log.close()
            handle.log = None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        # A finished child that was not reaped yet still answers signal 0.
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return done == 0


def _worker_with(job_id: str, store_url: str) -> int | None:
    """The pid of a live worker process started for this job id and run store, from the
    process table."""
    try:
        table = subprocess.run(
            ["ps", "-ww", "-e", "-o", "pid=,command="],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for row in table.splitlines():
        pid_text, _, command = row.strip().partition(" ")
        words = command.split()
        ours = "--store" in words and words[words.index("--store") + 1 :][:1] == [store_url]
        if "skein.worker" in words and job_id in words and ours and pid_text.isdigit():
            pid = int(pid_text)
            if pid != os.getpid() and _alive(pid):
                return pid
    return None


def _command_line(pid: int) -> str:
    try:
        return subprocess.run(
            ["ps", "-ww", "-o", "command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
