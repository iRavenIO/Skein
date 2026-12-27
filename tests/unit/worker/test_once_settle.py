"""Jobs of several runs that settle, free and start one key on a shared store, each as the engine
asks for it (docs/09 · Once records)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from skein.model.stores import StoreError
from skein.storage import once
from skein.storage.mirror import MirroredStore
from skein.storage.once_remote import RemoteOnce
from skein.testing.stores import MemoryRoot
from skein.worker.once import LEFT, record_call
from tests.unit.worker.test_cache import job
from tests.unit.worker.test_once_job import HASH, KEY

URL = "memory://settle"


class Shared:
    """The runs of several machines on one store. A test acts at one request of the first run."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp_path = tmp_path
        self.remote = MemoryRoot(URL)
        self.records = RemoteOnce(self.remote)
        self.requests = 0
        self.at: Callable[[str, str], bool] = lambda method, key: False
        self.act: Callable[[], None] | None = None
        for method in ("get", "put", "list", "delete", "upload", "download"):
            monkeypatch.setattr(self.remote, method, self._watched(method))

    def _watched(self, method: str) -> Callable[..., Any]:
        real = getattr(self.remote, method)

        def request(*args: Any, **more: Any) -> Any:
            self.requests += 1
            key = str(args[1] if method == "upload" else args[0])
            if self.act is not None and self.at(method, key):
                act, self.act = self.act, None
                act()
            return real(*args, **more)

        return request

    def store(self, run: str) -> MirroredStore:
        return MirroredStore(self.tmp_path / "runs" / run, self.remote, URL)

    def lose(self) -> None:
        """A run lost the answer."""
        record = once.OnceRecord(tuple(KEY), "started", "run-1", 1, job="run-1/1/run/1", hash=HASH)
        assert self.records.start(record) is None and self.records.lose(record)

    def after(self, run: str, action: str, file: bytes | None = None) -> bool:
        """The job of a run after its `OTHERWISE`. Whether it changed the record."""
        store, outputs = self.store(run), {}
        if file is not None:
            store.write_bytes("a.txt", file)
            outputs = {"file": {"$file": "a.txt", "root": "run"}}
        hold = {"named": False, "skipped": False, "line": f"{run}/1/"}
        given = job(
            run_id=run,
            execution=2,
            job_id=f"{run}/2/run/1",
            params={"action": action, "hold": hold, "outputs": outputs},
            options={"once": {"key": KEY, "hash": HASH}},
        )
        result = record_call(given, self.tmp_path, store, lambda text: text)
        assert result.code == 0, result.message
        return result.message != LEFT

    def file(self) -> bytes:
        """What a later run gets."""
        done = self.records.read(HASH)
        assert done is not None and done.state == "done"
        folder = self.tmp_path / "later"
        given = self.records.outputs_of(done, folder / "files", "files")
        return Path(folder, given["file"]["$file"]).read_bytes()


@pytest.fixture
def shared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shared:
    return Shared(tmp_path, monkeypatch)


@pytest.mark.parametrize(("action", "file"), [("free", None), ("settle", None), ("settle", b"c")])
def test_no_job_takes_the_record_of_one_that_runs(
    shared: Shared, action: str, file: bytes | None
) -> None:
    """Two runs settle one lost answer and a third starts the line, at each request in turn."""
    began: list[once.OnceRecord] = []

    def others() -> None:
        shared.after("run-a", "free")
        new = once.OnceRecord(tuple(KEY), "started", "run-d", 1, job="run-d/1/run/1", hash=HASH)
        if shared.records.start(new) is None:
            began.append(new)

    number, started = 0, 0
    while True:
        number += 1
        shared.remote.objects.clear()
        began.clear()
        shared.lose()
        last = shared.requests + number

        def now(method: str, key: str, last: int = last) -> bool:
            return shared.requests == last

        shared.at, shared.act = now, others
        shared.after("run-c", action, file)
        if shared.act is not None:  # it has not so many requests
            break
        started += len(began)
        for new in began:
            found = shared.records.read(HASH)
            assert found is not None and found.is_of(new), f"at request {number}"
            assert found.shown_state == "started", f"at request {number}"
        assert not shared.remote.list(f"once/{HASH}.claims/")
    assert number > 4 and started


def test_the_files_of_a_long_upload_are_of_one_job(
    shared: Shared, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A claim that is old while its job still works gives the record to nobody else."""
    monkeypatch.setattr("skein.storage.once_remote.STALE_S", -1.0)
    shared.lose()
    other: list[bool] = []
    shared.at = lambda method, key: method == "upload"
    shared.act = lambda: other.append(shared.after("run-b", "settle", b"b"))
    assert shared.after("run-a", "settle", b"a")
    assert other == [False]
    found = shared.records.read(HASH)
    assert found is not None and found.run == "run-a" and shared.file() == b"a"


def test_an_upload_that_fails_leaves_the_lost_answer(shared: Shared) -> None:
    shared.lose()
    before = shared.records.read(HASH)
    shared.remote.fail_next_put = f"{HASH}.files/"
    store = shared.store("run-a")
    store.write_bytes("a.txt", b"a")
    outputs = {"file": {"$file": "a.txt", "root": "run"}}
    mine = once.OnceRecord(tuple(KEY), "done", "run-a", 1, job="run-a/2/run/1", hash=HASH)
    with pytest.raises(StoreError):
        shared.records.finish(mine, outputs, store, lambda now: now is not None and now.lost)
    assert shared.records.read(HASH) == before
    assert shared.after("run-b", "settle", b"b") and shared.file() == b"b"
