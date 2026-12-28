"""The run store of a run that is kept elsewhere (docs/16 · The run store): a local run folder,
which all code reads and writes as before, and a remote root that gets every file of it."""

from __future__ import annotations

import builtins
import json
import os
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from skein.model.stores import RemoteRoot
from skein.storage.store import DirectoryStore

# The journal goes to the remote side as segments, and a lock file is about this machine.
LOCAL_ONLY = frozenset({"journal.jsonl", "lock"})
SETTINGS_VARIABLE = "SKEIN_STORE_SETTINGS"  # in the environment of a worker


@dataclass(frozen=True)
class StoreSettings:
    """What a worker needs to open the store itself: its settings, and for each secret one the
    variable that has the value. A worker gets the first as text and the second by name. `held`
    names every variable of the store's binding that holds a secret, to be masked."""

    values: dict[str, Any] = field(default_factory=dict)
    secret_env: dict[str, str] = field(default_factory=dict)
    held: tuple[str, ...] = ()

    def env(self) -> dict[str, str]:
        """The variable with the settings; none when there is nothing to say."""
        if not self.values and not self.secret_env and not self.held:
            return {}
        data: dict[str, Any] = {"settings": self.values, "secret_settings": self.secret_env}
        if self.held:
            data["held"] = self.held
        return {SETTINGS_VARIABLE: json.dumps(data, ensure_ascii=False)}

    @staticmethod
    def of(environ: Mapping[str, str]) -> StoreSettings:
        data = json.loads(environ.get(SETTINGS_VARIABLE) or "{}")
        values, secret_env = data.get("settings", {}), data.get("secret_settings", {})
        return StoreSettings(values, secret_env, tuple(data.get("held", ())))


class _Gone:
    """The remote side of a run that another engine went on with."""

    conditional = True

    def get(self, key: str) -> bytes:
        raise KeyError(key)

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        return True

    def list(self, prefix: str) -> list[str]:
        return []

    def delete(self, key: str) -> None: ...

    def download(self, key: str, to: Path) -> None:
        raise KeyError(key)

    def upload(self, path: Path, key: str) -> None: ...


class MirroredStore(DirectoryStore):
    """One run: the folder `<cache>/<run id>` and the keys `<run id>/…` of `remote`.

    A write goes to the local file and then to the remote object, and returns after both. A
    read takes the local file; what is only remote is fetched and kept. A file that a step
    writes by its path is sent with `publish`."""

    def __init__(
        self,
        root: str | Path,
        remote: RemoteRoot,
        url: str,
        settings: StoreSettings | None = None,
    ) -> None:
        super().__init__(root)
        self.remote, self._url = remote, url
        self.shared = remote
        self.settings = settings or StoreSettings()
        self._sent: dict[str, tuple[int, int]] = {}  # path -> size and time of the sent file

    def worker_settings(self) -> StoreSettings:
        """The settings for a worker. A store that lives in this process, as in a test, adds how
        another process reaches it."""
        more: dict[str, Any] = getattr(self.remote, "worker_settings", dict)()
        values = {**self.settings.values, **more}
        return StoreSettings(values, self.settings.secret_env, self.settings.held)

    @property
    def url(self) -> str:
        return self._url

    def disconnect(self) -> None:
        """Another engine has the run: from now on this one writes its local folder only."""
        self.remote = _Gone()

    def key(self, path: str) -> str:
        """The remote key of a path of this run."""
        name = PurePosixPath(path).as_posix()
        return self.root.name if name == "." else f"{self.root.name}/{name}"

    def _remote_files(self, path: str) -> builtins.list[str]:
        """The remote files that are this path, or are under it, as paths of the run."""
        key, start = self.key(path), len(self.root.name) + 1
        found = self.remote.list(key)
        return [k[start:] for k in found if k == key or k.startswith(key + "/")]

    def local_path(self, path: str) -> Path:
        target = super().local_path(path)
        if path not in LOCAL_ONLY and target != self.root and not target.exists():
            self.bring([path])
        return target

    def read_bytes(self, path: str) -> bytes:
        target = super().local_path(path)
        if path in LOCAL_ONLY or target.exists():
            return target.read_bytes()
        try:
            data = self.remote.get(self.key(path))
        except KeyError:
            raise FileNotFoundError(f"{path} is not in the run {self.root.name}") from None
        super().write_bytes(path, data)
        self._same(path)
        return data

    def write_bytes(self, path: str, data: bytes) -> None:
        super().write_bytes(path, data)
        if path not in LOCAL_ONLY:
            self._sent.pop(path, None)
            self.remote.put(self.key(path), data)
            self._same(path)

    def _same(self, path: str) -> None:
        """Remember that both sides have this file as it is now."""
        found = super().local_path(path).stat()
        self._sent[PurePosixPath(path).as_posix()] = (found.st_size, found.st_mtime_ns)

    def exists(self, path: str) -> bool:
        if super().local_path(path).exists():
            return True
        return path not in LOCAL_ONLY and bool(self._remote_files(path))

    def list(self, prefix: str = "") -> builtins.list[str]:
        there = super().local_path(prefix).exists()
        found = set(super().list(prefix) if there else ())
        return sorted(found.union(self._remote_files(prefix)))

    def fetch(self, paths: Iterable[str], to_dir: Path) -> None:
        """Copy files and folders from the remote side to `to_dir`. A file that is there stays."""
        destination = DirectoryStore(to_dir)
        for path in dict.fromkeys(paths):
            for file in self._remote_files(path):
                target = destination.local_path(file)
                if target.exists():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_name(f".{uuid4().hex}.part")
                try:
                    self.remote.download(self.key(file), temporary)
                    os.replace(temporary, target)
                    if destination.root == self.root:
                        self._same(file)
                finally:
                    temporary.unlink(missing_ok=True)

    def push(self, from_dir: Path, prefix: str = "") -> None:
        """Copy the files of a folder to the remote side, under `prefix`."""
        source = DirectoryStore(from_dir)
        for file in source.list():
            path = (PurePosixPath(prefix) / file).as_posix()
            if path not in LOCAL_ONLY:
                self.remote.upload(source.local_path(file), self.key(path))

    def bring(self, paths: Iterable[str]) -> None:
        self.fetch([path for path in paths if path not in LOCAL_ONLY], self.root)

    def publish(self, path: str) -> None:
        gone = [
            name
            for name in self._sent
            if (name == path or name.startswith(path + "/"))
            and not super(MirroredStore, self).local_path(name).exists()
        ]
        for name in gone:  # a step removed what was on both sides
            self.remote.delete(self.key(name))
            del self._sent[name]
        if not super().local_path(path).exists():
            return
        for file in super().list(path):
            if file in LOCAL_ONLY:
                continue
            local = super().local_path(file)
            try:
                found = local.stat()
                sent = (found.st_size, found.st_mtime_ns)
                if self._sent.get(file) != sent:
                    self.remote.upload(local, self.key(file))
                    self._sent[file] = sent
            except FileNotFoundError:
                if local.exists():
                    raise
                # A file that was there for a moment only, such as one that is being replaced.

    def forget_local(self, path: str) -> None:
        target = super().local_path(path)
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink(missing_ok=True)
        for known in [name for name in self._sent if name == path or name.startswith(path + "/")]:
            del self._sent[known]

    def clone(self, path: Path, to: str) -> str | None:
        """The clone costs nothing here, and an upload to the remote side."""
        found = super().clone(path, to)
        if found is not None:
            self.publish(found)
        return found
