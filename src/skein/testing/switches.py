"""Switches that run a whole test suite in another way, read from the environment by the pytest
plugin:

- `SKEIN_TEST_STORE=memory://suite`: every run whose store is a folder keeps that folder as its
  cache, and has its remote side in memory.
- `SKEIN_TEST_EXECUTOR=remote-test`, with the one above: every job of an executor that the core
  made runs in a process that shares only the store with the engine. A run with driver objects, or
  with an executor object of the test, stays as it is: those live in the process of the test. So
  does a test with the mark `own_executor`."""

from __future__ import annotations

import builtins
import contextlib
import dataclasses
import hashlib
import os
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from skein.api import Skein
from skein.api.project import Project
from skein.api.stores import Stores
from skein.env.config import ExecutorInstance
from skein.executors.inline import InlineExecutor
from skein.executors.local import LocalExecutor, LocalHandle
from skein.model.job import StepJob
from skein.model.protocols import Executor
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock, RunLocked
from skein.storage.store import DirectoryStore, is_folder
from skein.testing.remote_executor import TYPE, RemoteTestExecutor
from skein.testing.stores import MemoryRoot, MemoryStore

STORE = "SKEIN_TEST_STORE"
EXECUTOR = "SKEIN_TEST_EXECUTOR"
KEEP = threading.Event()  # set while a test with the mark `own_executor` runs
SUITE = os.getcwd()  # where pytest was started


CONFIGURED = vars(Stores)["store_url"].fget  # without the switch


class _SuiteRoot(MemoryRoot):
    """The remote side of a runs folder. The records of `ONCE` stay files beside the runs: tests
    look at them there, and engines that a test starts as processes of their own share them."""

    def __init__(self, url: str, runs: Path) -> None:
        super().__init__(url)
        self.runs = runs

    def _file(self, key: str) -> Path | None:
        return self.runs / key if key.startswith("once/") else None

    def get(self, key: str) -> bytes:
        file = self._file(key)
        if file is None:
            return super().get(key)
        try:
            return file.read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            raise KeyError(key) from None

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        file = self._file(key)
        if file is None:
            return super().put(key, data, if_absent=if_absent)
        file.parent.mkdir(parents=True, exist_ok=True)
        temporary = file.with_name(f"tmp-{uuid4().hex}")
        temporary.write_bytes(data)
        try:
            if if_absent:
                os.link(temporary, file)
            else:
                os.replace(temporary, file)
        except FileExistsError:
            return False
        finally:
            temporary.unlink(missing_ok=True)
        return True

    def list(self, prefix: str) -> builtins.list[str]:
        files = (self.runs / "once").rglob("*") if prefix.startswith("once") else ()
        found = [f.relative_to(self.runs).as_posix() for f in files if f.is_file()]
        return sorted([*super().list(prefix), *(key for key in found if key.startswith(prefix))])

    def delete(self, key: str) -> None:
        file = self._file(key)
        if file is None:
            return super().delete(key)
        file.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            file.parent.rmdir() if file.parent.name.endswith(".files") else None


def switch_store(patch: pytest.MonkeyPatch, base: str) -> None:
    """Every store that is a folder becomes the cache of a store under the URL `base`."""

    def store_url(project: Stores) -> str:
        url: str = CONFIGURED(project)
        if not is_folder(url):
            return url
        folder = project.runs_dir().resolve()
        url = f"{base}/{hashlib.sha256(str(folder).encode()).hexdigest()[:16]}"
        MemoryStore.roots.setdefault(url, _SuiteRoot(url, folder))
        return url

    patch.setattr(Stores, "store_url", property(store_url))
    for name in ("resume", "rerun"):
        patch.setattr(Skein, name, _after_reset(getattr(Skein, name)))


def _after_reset(method: Any) -> Any:
    def call(sk: Skein, run_id: str, *args: Any, **options: Any) -> Any:
        reset(sk, run_id)
        return method(sk, run_id, *args, **options)

    return call


def reset(sk: Skein, run_id: str) -> None:
    """Make the remote side of a run what its folder is: a test may have changed the folder, to
    make it that of an engine that stopped early."""
    folder = sk.runs_dir() / run_id
    if not run_id or not (folder / "run.json").is_file() or not is_folder(CONFIGURED(sk)):
        return
    lock = RunLock(RunLayout(run_id, DirectoryStore(folder)))
    try:
        lock.acquire()
    except RunLocked:
        return
    try:
        remote = MemoryStore.root(sk.store_url)
        for key in remote.list(f"{run_id}/"):
            remote.delete(key)
        for path in (p for p in Path(folder).rglob("*") if p.is_file()):
            name = path.relative_to(folder).as_posix()
            if name == "journal.jsonl":
                name = "journal/00000001.jsonl"
            if name != "lock" and (path.stat().st_size or name != "journal/00000001.jsonl"):
                remote.upload(path, f"{run_id}/{name}")
    finally:
        lock.release()


class _WithoutLocator(LocalHandle):
    """In place of an inline job, which the journal records without a locator."""

    @property
    def locator(self) -> str | None:
        return None


class _SuiteExecutor(RemoteTestExecutor):
    """Its image has the modules of the suite too, and a missing secret has the same problem as
    with the executor that it replaces."""

    engine_environment = True
    inline = False

    def submit(self, job: StepJob) -> LocalHandle:
        handle = super().submit(job)
        if self.inline:
            handle.__class__ = _WithoutLocator
        return handle

    def base_env(self) -> dict[str, str]:
        env = super().base_env()
        env["PYTHONPATH"] = os.pathsep.join([env["PYTHONPATH"], SUITE])
        return env


def switch_executor(patch: pytest.MonkeyPatch) -> None:
    """Every executor that the project or a name gives becomes a `remote-test`."""
    chosen = Project._chosen

    def replaced(project: Project, executor: Any, objects: Any) -> dict[str, Executor]:
        found = chosen(project, executor, objects)
        given_one = not (executor is None or isinstance(executor, str))
        if objects is not None or given_one or KEEP.is_set():
            return found
        return {name: _elsewhere(name, given) for name, given in found.items()}

    patch.setattr(Project, "_chosen", replaced)
    for name in ("run", "resume", "rerun"):
        patch.setattr(Skein, name, _and_bring(getattr(Skein, name)))


def _elsewhere(name: str, given: Executor) -> Executor:
    if type(given) not in (LocalExecutor, InlineExecutor):
        return given
    old: ExecutorInstance = given.config  # type: ignore[attr-defined]
    if old.store == "sync":  # the test says itself how its jobs run
        return given
    far = _SuiteExecutor(
        dataclasses.replace(old, name=name, type=TYPE, store="sync", project="image")
    )
    far.inline = type(given) is InlineExecutor
    far.offers, far.max_jobs = given.offers, given.max_jobs
    return far


def _and_bring(method: Any) -> Any:
    """Tests look into the folder of a run: give it what the jobs left in the store."""

    def call(sk: Skein, *args: Any, **options: Any) -> Any:
        run = method(sk, *args, **options)
        if KEEP.is_set() or run.id is None or run.dir is None:
            return run
        if not is_folder(sk.store_url):
            root = MemoryStore.root(sk.store_url)
            for key in root.list(f"{run.id}/"):
                name = key.removeprefix(f"{run.id}/")
                if name != "engine.lock" and not name.startswith("journal/"):
                    (run.dir / name).parent.mkdir(parents=True, exist_ok=True)
                    root.download(key, run.dir / name)
        return run

    return call


def install(patch: pytest.MonkeyPatch) -> None:
    base, executor = os.environ.get(STORE), os.environ.get(EXECUTOR)
    if base:
        switch_store(patch, base)
    if executor:
        if executor != TYPE or not base:
            raise pytest.UsageError(f"{EXECUTOR} can be {TYPE}, and needs {STORE}")
        switch_executor(patch)
