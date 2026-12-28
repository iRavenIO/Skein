"""What a worker does when the run store is no folder: opens it, and with access `sync` fetches
its job and pushes what the job made (docs/16 · The run store)."""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import os
import shutil
import signal
import tempfile
from collections.abc import Iterator, Mapping, MutableMapping
from pathlib import Path, PurePosixPath
from typing import Any

from skein.look.failures import failure
from skein.model.job import StepJob
from skein.model.result import Result
from skein.model.serialize import from_json
from skein.model.settings import with_secrets
from skein.model.stores import RemoteRoot, StoreError
from skein.sdk.stores import load_store, scheme_of
from skein.storage.mirror import SETTINGS_VARIABLE, MirroredStore, StoreSettings
from skein.storage.once import RECORD_ONCE_ID
from skein.storage.project_archive import ARCHIVE_ID, fetch_archive
from skein.storage.staging import STAGE_ID, bring, staged_in
from skein.storage.store import is_folder
from skein.worker.slots import SLOTS

ENGINE_ID = "skein.builtin.engine:run"  # the built-in step whose job is an engine


def open_remote(url: str, environ: Mapping[str, str]) -> RemoteRoot:
    """The store of a URL, with the settings that the engine put into the environment."""
    plugin, reason = load_store(scheme_of(url))
    if plugin is None:
        raise StoreError(f"{url} cannot be opened: {reason}")
    given = StoreSettings.of(environ)
    try:
        return plugin.open(url, with_secrets(given.values, given.secret_env, environ))
    except StoreError:
        raise
    except Exception as error:
        raise StoreError(f"{url} cannot be opened: {type(error).__name__}: {error}") from error


def needs_store(job: StepJob) -> bool:
    """Whether a job must reach the store itself, also when it sees the run folder."""
    return "once" in job.options or job.step in (RECORD_ONCE_ID, ARCHIVE_ID, STAGE_ID)


def shared_of(job: StepJob, environ: Mapping[str, str]) -> RemoteRoot | None:
    """The remote side for a worker that sees the run folder: only the records of `ONCE` and
    the archive of the project are outside it."""
    url = str(job.options.get("store", {}).get("url", ""))
    return open_remote(url, environ) if url and not is_folder(url) and needs_store(job) else None


def store_values(environ: Mapping[str, str]) -> list[str]:
    """The secret values of the store's settings and of its driver contract, to be masked."""
    given = StoreSettings.of(environ)
    names = dict.fromkeys([*given.secret_env.values(), *given.held])
    return [environ[name] for name in names if name in environ]


def hide_settings(environ: MutableMapping[str, str], job: StepJob) -> list[str]:
    """Remove what was only for opening the store, so that no step finds it. The secret values
    that were there, to be masked."""
    given = StoreSettings.of(environ)
    values = store_values(environ)
    declared = set(job.env.values())
    for name in (SETTINGS_VARIABLE, *given.secret_env.values()):
        if name not in declared:
            environ.pop(name, None)
    return values


def is_engine(job: StepJob) -> bool:
    return job.step == ENGINE_ID


def run_engine(run: SyncRun, project: Path, environ: Mapping[str, str]) -> Result:
    """The job is an engine. The API is above the worker, so it is imported only here."""
    work = importlib.import_module("skein.api.engine_worker").work
    result: Result = work(
        run.job, project, run.folder / "runs", run.store.root / run.logdir, environ
    )
    return result


class Terminated(BaseException):
    """The executor asked the worker to end. No step catches it by mistake: it is no Exception."""


@contextlib.contextmanager
def ends_on_request() -> Iterator[None]:
    """SIGTERM ends the work in order, so that the temporary folder goes."""

    def end(number: int, frame: Any) -> None:
        raise Terminated

    try:
        before = signal.signal(signal.SIGTERM, end)
    except ValueError:  # not in the main thread: as in a test
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before)


class SyncRun:
    """The run folder of one job, in a temporary folder."""

    def __init__(self, url: str, run_id: str, path: str, environ: Mapping[str, str]) -> None:
        self.path = path  # of job.json, in the run
        self.logdir = PurePosixPath(path).parent.as_posix()
        remote = open_remote(url, environ)
        self.folder = Path(tempfile.mkdtemp(prefix="skein-job-"))
        try:
            self.store = MirroredStore(self.folder / run_id, remote, url)
            self.job = from_json(StepJob, json.loads(self.store.read_bytes(path)))
            # The jobs of one line share its work folder: `check` finds what `begin` wrote.
            staged = list(staged_in([self.job.params, self.job.options.get("once")]))
            keys = {key for key, _, _ in staged}
            for key, place, folder in staged:
                bring(remote, key, self.folder / place, folder)
            inputs = [name for name in self.job.inputs if name not in keys]
            self.store.bring([*inputs, self.job.workdir, *self._states()])
            self._link_slots(url)
            self.project = self._project(remote)
        except BaseException:
            self.close()
            raise

    def _project(self, remote: RemoteRoot) -> Path | None:
        """The project from its archive; None when the worker has it already."""
        given = self.job.options.get("project", {})
        if given.get("mode") != "snapshot":
            return None
        if not given.get("snapshot"):
            raise ValueError("the job names no archive of the project")
        target = self.folder / "project"
        fetch_archive(remote, str(given["snapshot"]), target)
        return target

    def _states(self) -> list[str]:
        """The folders in which the drivers of the job keep their state."""
        return [str(b["state"]) for b in self.job.drivers.values() if b.get("state")]

    def _link_slots(self, url: str) -> None:
        """The slots of `max_concurrent` are for all workers of a machine: one folder per store."""
        name = hashlib.sha256(url.encode()).hexdigest()[:16]
        shared = Path(tempfile.gettempdir()) / f"skein-slots-{os.getuid()}" / name
        shared.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.folder / SLOTS).symlink_to(shared)

    def push(self) -> None:
        """Send what the job made. `result.json` comes later: when it is there, so is the rest."""
        for path in (self.job.workdir, self.logdir, *self._states()):
            self.store.publish(path)

    def push_logs(self) -> None:
        with contextlib.suppress(Exception):
            self.store.publish(self.logdir)

    def close(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def say(message: str, why: str, do: str) -> None:
    failure(f"skein worker: {message}", why, do)
