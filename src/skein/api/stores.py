"""The run store of a project: its address, its folder, and the files of one run in it."""

from __future__ import annotations

import traceback
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.env.masking import Masker
from skein.model.plan import Problem
from skein.model.stores import RemoteRoot, StoreError
from skein.registry.stores import StoreAccess, store_access
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.logs import append_log
from skein.storage.mirror import MirroredStore, StoreSettings
from skein.storage.once import FOLDER, LocalOnce
from skein.storage.once_remote import Records, RemoteOnce
from skein.storage.store import DirectoryStore, is_folder, open_store, run_name

if TYPE_CHECKING:
    from skein.env.config import ProjectConfig
    from skein.registry import Registry


@dataclass(frozen=True)
class Inside:
    """An engine that runs as a job on an instance (docs/16 · The engine as a job): its worker
    has opened the store, and gives it a folder of its own."""

    on: str
    access: StoreAccess
    cache: Path
    snapshot: str | None = None  # the key of the archive in which it works

    @property
    def beside(self) -> str:
        """The name of the instance for the lines that run beside this engine."""
        return beside_name(self.on)


def beside_name(on: str) -> str:
    return f"{on}:engine"


def store_problem(text: str) -> Problem:
    hint = "Check [store] in skein.toml, the settings of its binding, and that it can be reached."
    return Problem("C009", text, None, hint)


class Stores:
    """The part of a project that chooses the store. No other module looks at its URL."""

    root: str | Path
    runs: str | Path | None
    settings: Mapping[str, Any] | None
    config: ProjectConfig
    registry: Registry
    inside: Inside | None

    @property
    def environment(self) -> Mapping[str, str]:
        raise NotImplementedError

    def runs_dir(self) -> Path:
        """The folder with one folder per run: the store itself, or the local side of a remote
        one (`[store] cache`)."""
        if self.inside is not None:
            return self.inside.cache
        url = self.config.store_url
        given = url.removeprefix("file://") if is_folder(url) else self.config.store_cache
        runs = Path(self.runs or given)
        return runs if runs.is_absolute() else Path(self.root) / runs

    @property
    def store_url(self) -> str:
        """The address of the run store. `runs` names a folder and replaces a remote one."""
        if self.inside is not None:
            return self.inside.access.url
        if self.runs is None and not is_folder(self.config.store_url):
            return self.config.store_url
        return f"file://{self.runs_dir()}"

    def store_access(self) -> StoreAccess | None:
        """How the remote store is opened; None when the store is a folder."""
        if self.inside is not None:
            return self.inside.access
        url = self.store_url
        if is_folder(url):
            return None
        return store_access(self.registry, self.environment, self.settings, url)

    def claim_run(self) -> str:
        """The id of a new run that no run has, here or in the remote store, with its folder made
        here. An id ends in four random characters, so two runs that begin in the same second
        can draw the same one. The second would then write over the `run.json` of the first,
        and in one folder append to its journal and take its results for its own."""
        for _ in range(100):
            run_id = new_run_id()
            folder = self.runs_dir() / run_id
            try:
                folder.mkdir(parents=True, exist_ok=False)
            except FileExistsError:
                if folder.exists():
                    continue
            except OSError:
                pass  # the start of the run says what is wrong with the folder
            if not self._stored(run_id):
                return run_id
            folder.rmdir()
        raise RuntimeError(f"no free run id in {self.runs_dir()}")

    def _stored(self, run_id: str) -> bool:
        """Whether the remote store has a file of this run, as of a run on another machine.
        Another machine can still take the id between this look and the first write; that gap
        is accepted."""
        try:
            remote = self.remote_root()
            return remote is not None and bool(remote.list(f"{run_id}/"))
        except StoreError:
            return False  # the start of the run says that the store does not answer

    def open_run(self, run_id: str) -> DirectoryStore:
        """The files of one run. Raises `StoreError` when the remote store cannot be opened."""
        access = self.store_access()
        if access is None:
            return open_store(f"file://{self.runs_dir()}", run_id)
        folder = self.runs_dir() / run_name(run_id)
        settings = StoreSettings(access.settings, access.secret_env, access.held)
        return MirroredStore(folder, access.open(self.environment), access.url, settings)

    def remote_root(self) -> RemoteRoot | None:
        """The remote store with every run in it; None when the store is a folder."""
        access = self.store_access()
        return access.open(self.environment) if access is not None else None

    def store_error(self, error: Exception) -> ValueError:
        """That the store does not answer, for a command that only reads."""
        text = Masker(self.store_secrets()).mask(str(error))
        return ValueError(f"the run store {self.store_url} cannot be read: {text}")

    @contextmanager
    def asking(self, run_id: str | None = None) -> Iterator[None]:
        """Around requests to the store for the run `run_id`. When the plugin failed and this
        machine has that run, the masked traceback goes to its log, and the error says where."""
        try:
            yield
        except StoreError as error:
            cause = error.__cause__
            folder = self.runs_dir() / str(run_id)
            if run_id is None or cause is None or not (folder / "run.json").is_file():
                raise
            store = open_store(f"file://{self.runs_dir()}", run_id)
            log = RunLayout(run_id, store).core_log
            text = "".join(traceback.format_exception(error))
            try:
                append_log(store, log, text, Masker(self.store_secrets()).mask)
            except OSError:
                raise error from cause
            raise StoreError(f"{error}; the traceback is in {store.root / log}") from cause

    def once_records_place(self) -> Records:
        """Where the records of `ONCE` are: beside the runs."""
        access = self.store_access()
        if access is None:
            return LocalOnce(self.runs_dir() / FOLDER)
        return RemoteOnce(access.open(self.environment))

    def store_problems(self) -> list[Problem]:
        """Why the remote store cannot be used: its settings, or it does not open."""
        access = self.store_access()
        if access is None:
            return []
        if access.problems:
            return list(access.problems)
        try:
            access.open(self.environment)
        except StoreError as error:
            text = Masker(access.secrets(self.environment)).mask(str(error))
            return [store_problem(text)]
        return []

    def store_secrets(self) -> list[str]:
        """The secret values of the store's settings, to be masked."""
        access = self.store_access()
        return access.secrets(self.environment) if access is not None else []
