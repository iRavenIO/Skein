"""`memory://`: a run store in the memory of this process, for tests. A worker that this process
starts reaches the same objects over a socket of the machine."""

from __future__ import annotations

import builtins
import contextlib
import os
import secrets
import tempfile
import threading
import time
from collections.abc import Mapping
from multiprocessing.connection import Client, Connection, Listener
from pathlib import Path
from typing import Any, ClassVar

from skein.model.stores import RemoteRoot, StoreError


class MemoryRoot:
    """The objects of one `memory://` URL, with switches for tests:

    - `conditional = False`: a store that ignores the condition of `put`;
    - `fail_next_put = True`, or a text that is part of the key: that put raises `StoreError`;
    - `delay`: the seconds that each request takes.

    `puts` has the key of every object in the order in which they were written."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.objects: dict[str, bytes] = {}
        self.puts: builtins.list[str] = []
        self.conditional = True
        self.fail_next_put: bool | str = False
        self.delay = 0.0
        self._lock = threading.Lock()

    def _wait(self) -> None:
        if self.delay:
            time.sleep(self.delay)

    def get(self, key: str) -> bytes:
        self._wait()
        with self._lock:
            return self.objects[key]

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        self._wait()
        with self._lock:
            fail = self.fail_next_put
            if fail is True or (isinstance(fail, str) and fail and fail in key):
                self.fail_next_put = False
                raise StoreError(f"{self.url} refused {key} (a test asked for it)")
            if if_absent and self.conditional and key in self.objects:
                return False
            self.objects[key] = bytes(data)
            self.puts.append(key)
            return True

    def list(self, prefix: str) -> builtins.list[str]:
        self._wait()
        with self._lock:
            return sorted(key for key in self.objects if key.startswith(prefix))

    def delete(self, key: str) -> None:
        self._wait()
        with self._lock:
            self.objects.pop(key, None)

    def download(self, key: str, to: Path) -> None:
        Path(to).write_bytes(self.get(key))

    def upload(self, path: Path, key: str) -> None:
        self.put(key, Path(path).read_bytes())

    def worker_settings(self) -> dict[str, Any]:
        """What the store plugin in another process needs to reach these objects."""
        return _server().settings


class MemoryStore:
    """The store plugin of `memory://<name>`. Every open of one URL gives the same objects, as
    long as the process lives."""

    scheme = "memory"
    roots: ClassVar[dict[str, MemoryRoot]] = {}

    def open(self, url: str, settings: Mapping[str, Any]) -> RemoteRoot:
        if "socket" in settings and settings.get("process") != os.getpid():
            return _ServedRoot(url, str(settings["socket"]), str(settings["key"]))
        return self.root(url)

    @classmethod
    def root(cls, url: str) -> MemoryRoot:
        return cls.roots.setdefault(url, MemoryRoot(url))


class _Server:
    """Answers the requests of other processes for the objects of this one."""

    def __init__(self) -> None:
        # Not under the temporary folder of the tests: the path of a socket must be short.
        self.folder = tempfile.mkdtemp(prefix="sk-", dir="/tmp")
        address, key = f"{self.folder}/s", secrets.token_hex(16)
        self.settings = {"socket": address, "key": key, "process": os.getpid()}
        self.listener = Listener(address, "AF_UNIX", backlog=64, authkey=key.encode())
        threading.Thread(target=self._accept, name="skein-memory-store", daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                connection = self.listener.accept()
            except Exception:  # a client that went away in the middle of its greeting
                continue
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection: Connection[Any, Any]) -> None:
        with connection, contextlib.suppress(EOFError, OSError):
            while True:
                url, method, args, options = connection.recv()
                root = MemoryStore.root(url)
                try:
                    found = getattr(root, method)
                    connection.send((True, found(*args, **options) if callable(found) else found))
                except (KeyError, StoreError) as error:
                    connection.send((False, error))

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.listener.close()  # removes the socket
        with contextlib.suppress(OSError):
            os.rmdir(self.folder)


_SERVERS: dict[int, _Server] = {}  # by process: a fork has none
_STARTING = threading.Lock()


def _server() -> _Server:
    import atexit

    with _STARTING:
        if os.getpid() not in _SERVERS:
            _SERVERS[os.getpid()] = server = _Server()
            atexit.register(server.close)
        return _SERVERS[os.getpid()]


class _ServedRoot:
    """The objects of the process that started this one."""

    def __init__(self, url: str, socket: str, key: str) -> None:
        self.url = url
        try:
            self._connection = Client(socket, "AF_UNIX", authkey=key.encode())
        except (OSError, EOFError) as error:
            raise StoreError(f"{url}: the process that has the objects is gone") from error
        self._lock = threading.Lock()
        self.conditional = bool(self._ask("conditional"))

    def _ask(self, method: str, *args: Any, **options: Any) -> Any:
        try:
            with self._lock:
                self._connection.send((self.url, method, args, options))
                fine, answer = self._connection.recv()
        except (EOFError, OSError) as error:
            raise StoreError(f"{self.url}: the process that has the objects is gone") from error
        if not fine:
            raise answer
        return answer

    def get(self, key: str) -> bytes:
        data: bytes = self._ask("get", key)
        return data

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        return bool(self._ask("put", key, data, if_absent=if_absent))

    def list(self, prefix: str) -> builtins.list[str]:
        found: builtins.list[str] = self._ask("list", prefix)
        return found

    def delete(self, key: str) -> None:
        self._ask("delete", key)

    def download(self, key: str, to: Path) -> None:
        Path(to).write_bytes(self.get(key))

    def upload(self, path: Path, key: str) -> None:
        self.put(key, Path(path).read_bytes())
