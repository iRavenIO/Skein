"""The records of ONCE in a remote store (docs/09 · Once records)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from skein.api import once as person
from skein.model.stores import StoreError
from skein.storage import once
from skein.storage.mirror import MirroredStore
from skein.storage.once import LocalOnce
from skein.storage.once_remote import RemoteOnce, records_of
from skein.storage.store import DirectoryStore
from skein.testing.stores import MemoryRoot
from tests.unit.storage.test_once import KEY, record

HASH = once.key_hash(KEY)


@pytest.fixture
def remote() -> MemoryRoot:
    return MemoryRoot("memory://test")


def test_the_place_is_that_of_the_store(tmp_path: Path, remote: MemoryRoot) -> None:
    local = records_of(DirectoryStore(tmp_path / "runs/run-1"))
    assert isinstance(local, LocalOnce) and local.root == tmp_path / "runs/once"
    there = records_of(MirroredStore(tmp_path / "runs/run-1", remote, "memory://test"))
    assert isinstance(there, RemoteOnce) and there.remote is remote


def test_a_record_and_its_files(tmp_path: Path, remote: MemoryRoot) -> None:
    store = DirectoryStore(tmp_path / "run-1")
    store.write_bytes("steps/1/files/a.txt", b"a")
    store.write_bytes("steps/1/files/d/b.txt", b"b")
    records = RemoteOnce(remote)
    assert records.start(record()) is None
    assert json.loads(remote.get(f"once/{HASH}.json"))["state"] == "started"
    outputs = {
        "one": {"$file": "steps/1/files/a.txt", "root": "run"},
        "all": [{"$folder": "steps/1/files/d", "root": "run"}],
        "n": 1,
    }
    records.finish(record(), outputs, store)
    assert remote.puts[-1] == f"once/{HASH}.json"
    done = records.read(HASH)
    assert done is not None and done.state == "done" and records.list() == [done]
    given = records.outputs_of(done, tmp_path / "run-2/steps/9/files", "steps/9/files")
    names = given["one"]["$file"], given["all"][0]["$folder"]
    assert (tmp_path / "run-2" / names[0]).read_bytes() == b"a"
    assert (tmp_path / "run-2" / names[1] / "b.txt").read_bytes() == b"b"
    assert records.forget(HASH) and not records.forget(HASH)
    assert remote.objects == {} and records.list() == [] and records.read(HASH) is None


@pytest.mark.parametrize("conditional", [True, False])
def test_a_second_start_gives_the_record_that_is_there(
    remote: MemoryRoot, conditional: bool
) -> None:
    remote.conditional = conditional
    RemoteOnce(remote).start(record())
    before = RemoteOnce(remote).start(record(run="run-2"))
    assert before is not None and (before.run, before.state) == ("run-1", "started")


def test_of_many_jobs_at_the_same_time_one_starts(remote: MemoryRoot) -> None:
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda n: RemoteOnce(remote).start(record(run=f"r{n}")), range(40)))
    assert found.count(None) == 1


def test_a_record_that_cannot_be_read(remote: MemoryRoot) -> None:
    remote.put(f"once/{HASH}.json", b"{")
    with pytest.raises(ValueError, match="cannot be read"):
        RemoteOnce(remote).start(record())
    assert RemoteOnce(remote).list() == []


FILE = {"file": {"$file": "a.txt", "root": "run"}}
CLAIMS = f"once/{HASH}.claims/"
FILES = f"once/{HASH}.files/"


class Watched(MemoryRoot):
    """Calls a second writer just before the n-th request of the first. The second runs in a
    thread of its own; the first goes on when it has ended or a claim was refused to it."""

    def __init__(self) -> None:
        super().__init__("memory://watched")
        self.requests = 0
        self.at = 0
        self.act: Callable[[], object] | None = None
        self.second: threading.Thread | None = None
        self.waits = threading.Event()
        self.failed: list[BaseException] = []

    def _request(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        self.requests += 1
        if self.act is None or self.requests != self.at:
            return
        act, self.act = self.act, None

        def run() -> None:
            try:
                act()
            except BaseException as error:
                self.failed.append(error)
            finally:
                self.waits.set()

        self.second = threading.Thread(target=run)
        self.second.start()
        assert self.waits.wait(20)

    def get(self, key: str) -> bytes:
        self._request()
        return super().get(key)

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        self._request()
        done = super().put(key, data, if_absent=if_absent)
        if not done and key.startswith(CLAIMS):
            self.waits.set()
        return done

    def list(self, prefix: str) -> list[str]:
        self._request()
        return super().list(prefix)

    def delete(self, key: str) -> None:
        self._request()
        super().delete(key)

    def upload(self, path: Path, key: str) -> None:
        self._request()
        super().upload(path, key)


def _run_folder(path: Path, text: bytes = b"a") -> DirectoryStore:
    store = DirectoryStore(path)
    store.write_bytes("a.txt", text)
    return store


def _between(
    prepare: Callable[[RemoteOnce], object],
    first: Callable[[RemoteOnce], Any],
    second: Callable[[RemoteOnce], Any],
    check: Callable[[Watched, Any, Any, int], None],
) -> None:
    """`second` just before each request of `first` in turn."""
    number = 0
    while True:
        number += 1
        remote = Watched()
        records = RemoteOnce(remote)
        prepare(records)
        found: list[Any] = []
        remote.requests, remote.at = 0, number
        remote.act = lambda records=records, found=found: found.append(second(records))
        result = first(records)
        if remote.act is not None:  # it has not so many requests
            assert number > 3
            return
        assert remote.second is not None
        remote.second.join(20)
        assert not remote.second.is_alive() and not remote.failed, remote.failed
        assert not [key for key in remote.objects if key.startswith(CLAIMS)], number
        check(remote, result, found[0], number)


def _whole(remote: Watched, number: int = 0) -> once.OnceRecord | None:
    """The record, after a look that every file that it names is there, and that without a
    record there is no file."""
    record_ = RemoteOnce(remote).read(HASH)
    files = [key for key in remote.objects if key.startswith(FILES)]
    if record_ is None:
        assert files == []
    else:
        for value in (one for one in record_.outputs.values() if isinstance(one, dict)):
            assert FILES + value["$file"] in remote.objects, (number, remote.puts)
    return record_


def _says_done(records: RemoteOnce) -> list[dict[str, Any]]:
    return person.done(records, HASH[:12], KEY[0])


@pytest.mark.parametrize("order", ["the job first", "the person first"])
@pytest.mark.parametrize("outputs", [{"n": 1}, FILE], ids=["a value", "a file"])
def test_done_by_a_person_while_the_job_finishes(
    tmp_path: Path, order: str, outputs: dict[str, Any]
) -> None:
    store = _run_folder(tmp_path / "run-1")

    def job(records: RemoteOnce) -> bool:
        return records.finish(record(), outputs, store)

    def check(remote: Watched, one: Any, other: Any, number: int) -> None:
        assert (one if order == "the job first" else other) is True, number
        now = _whole(remote, number)
        assert now is not None and now.state == "done", number
        assert set(now.outputs) == set(outputs) and not now.skipped, number

    first, second = (job, _says_done) if order == "the job first" else (_says_done, job)
    _between(lambda records: records.start(record()), first, second, check)


@pytest.mark.parametrize("order", ["the job first", "the person first"])
def test_done_by_a_person_while_the_job_loses_the_answer(order: str) -> None:
    def job(records: RemoteOnce) -> bool:
        return records.lose(record())

    def check(remote: Watched, one: Any, other: Any, number: int) -> None:
        said = other if order == "the job first" else one
        now = _whole(remote, number)
        assert now is not None, number
        if said:  # what the person was told stays
            assert now.state == "done" and now.skipped, number
        else:
            assert now.lost, number

    first, second = (job, _says_done) if order == "the job first" else (_says_done, job)
    _between(lambda records: records.start(record()), first, second, check)


@pytest.mark.parametrize("order", ["the job first", "the person first"])
def test_forget_while_the_job_finishes(tmp_path: Path, order: str) -> None:
    store = _run_folder(tmp_path / "run-1")

    def job(records: RemoteOnce) -> bool:
        return records.finish(record(), FILE, store)

    def forget(records: RemoteOnce) -> bool:
        return records.forget(HASH)

    def check(remote: Watched, one: Any, other: Any, number: int) -> None:
        _whole(remote, number)

    first, second = (job, forget) if order == "the job first" else (forget, job)
    _between(lambda records: records.start(record()), first, second, check)


def test_another_job_after_forget_keeps_its_files(tmp_path: Path) -> None:
    mine, theirs = _run_folder(tmp_path / "run-1"), _run_folder(tmp_path / "run-2", b"b")
    new = record(run="run-2")

    def job(records: RemoteOnce) -> bool:
        return records.finish(record(), FILE, mine)

    def other(records: RemoteOnce) -> None:
        records.forget(HASH)
        assert records.start(new) is None and records.finish(new, FILE, theirs)

    def check(remote: Watched, one: Any, found: Any, number: int) -> None:
        now = _whole(remote, number)
        assert now is not None and now.is_of(new) and now.state == "done", number
        assert remote.objects[FILES + now.outputs["file"]["$file"]] == b"b", number
        assert [key for key in remote.objects if key.startswith(FILES)] == [
            FILES + now.outputs["file"]["$file"]
        ], number

    _between(lambda records: records.start(record()), job, other, check)


def test_a_person_deletes_no_files_of_a_job_at_work(remote: MemoryRoot) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    remote.put(f"{FILES}x/0-a.txt", b"a")  # the job is uploading
    assert _says_done(records)
    assert remote.get(f"{FILES}x/0-a.txt") == b"a"


@pytest.mark.parametrize("fails", [f"{HASH}.json", f"{HASH}.files/"])
def test_a_claim_is_given_back_after_an_error(
    tmp_path: Path, remote: MemoryRoot, fails: str
) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    remote.fail_next_put = fails
    with pytest.raises(StoreError):
        records.finish(record(), FILE, _run_folder(tmp_path / "run-1"))
    assert remote.list(CLAIMS) == []
    assert records.finish(record(), FILE, _run_folder(tmp_path / "run-1"))


def test_a_job_that_gets_no_claim_gives_up_and_leaves_no_file(
    tmp_path: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("skein.storage.once_remote.WAIT_S", 0.1)
    records = RemoteOnce(remote)
    records.start(record())
    seen = records.read(HASH)
    assert seen is not None and records._claim(seen) is not None  # a job that is gone holds it
    assert not records.finish(record(), FILE, _run_folder(tmp_path / "run-1"))
    assert not records.lose(record())
    assert records.read(HASH) == seen and remote.list(FILES) == []


def test_a_job_of_a_call_waits_for_the_claim_of_a_person(remote: MemoryRoot) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    seen = records.read(HASH)
    assert seen is not None
    claim = records._claim(seen)
    assert claim is not None
    give_back = threading.Timer(0.2, remote.delete, [claim])
    give_back.start()
    assert records.finish(record(), {"value": 1}, None, lambda now: True, patient=True)
    give_back.join()


def test_a_record_of_version_0_9_is_read(tmp_path: Path, remote: MemoryRoot) -> None:
    records = RemoteOnce(remote)
    old = once.finished(record(), {"file": {"$file": "0-a.txt", "root": "once"}})
    remote.put(f"once/{HASH}.json", json.dumps(old.to_json()).encode())
    remote.put(f"{FILES}0-a.txt", b"a")
    found = records.read(HASH)
    assert found is not None
    given = records.outputs_of(found, tmp_path / "files", "files")
    assert (tmp_path / given["file"]["$file"]).read_bytes() == b"a"


class Killed(BaseException):
    """The machine of a job is gone: nothing of the job runs any more."""


def test_a_second_copy_of_a_job_takes_no_file_of_the_first(
    tmp_path: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job tried again has the same identity while the first attempt still uploads."""
    one, two = _run_folder(tmp_path / "run-1"), _run_folder(tmp_path / "run-1b", b"b")
    records = RemoteOnce(remote)
    records.start(record())
    upload = remote.upload

    def then_the_second(path: Path, key: str) -> None:
        def dies(path: Path, key: str) -> None:
            raise Killed

        upload(path, key)
        monkeypatch.setattr(remote, "upload", dies)
        with pytest.raises(Killed):
            records.finish(record(), FILE, two)
        assert remote.get(key) == b"a"  # the second deleted nothing of the first
        monkeypatch.setattr(remote, "upload", upload)

    monkeypatch.setattr(remote, "upload", then_the_second)
    assert not records.finish(record(), FILE, one)
    now = records.read(HASH)
    assert now is not None and now.state == "started"
    assert remote.list(FILES) == []  # the first removed its own
    assert records.finish(record(), FILE, two)


def test_two_copies_of_a_job_finish_at_once(tmp_path: Path) -> None:
    one, two = _run_folder(tmp_path / "run-1"), _run_folder(tmp_path / "run-1b", b"b")

    def check(remote: Watched, first: Any, second: Any, number: int) -> None:
        now = _whole(remote, number)
        assert now is not None and (first or second), number
        assert now.state == "done" and len(remote.list(FILES)) == 1, number

    _between(
        lambda records: records.start(record()),
        lambda records: records.finish(record(), FILE, one),
        lambda records: records.finish(record(), FILE, two),
        check,
    )


def test_a_forget_that_gets_no_claim_leaves_no_record(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("skein.storage.once_remote.WAIT_S", 0.1)
    records = RemoteOnce(remote)
    records.start(record())
    seen = records.read(HASH)
    assert seen is not None and records._claim(seen) is not None
    remote.put(f"{FILES}x/0-a.txt", b"a")
    done = once.finished(record(), {"file": {"$file": "x/0-a.txt", "root": "once"}})
    delete, late = remote.delete, [done]

    def then_the_job_writes(key: str) -> None:
        delete(key)
        if key == f"once/{HASH}.json" and late:
            remote.put(key, json.dumps(late.pop().to_json()).encode())

    monkeypatch.setattr(remote, "delete", then_the_job_writes)
    assert records.forget(HASH)
    assert records.read(HASH) is None and remote.list(FILES) == []


def test_forget_leaves_the_claim_of_a_new_record(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    delete = remote.delete

    def then_a_new_claim(key: str) -> None:
        delete(key)
        if key == f"once/{HASH}.json":
            remote.put(f"{CLAIMS}new.1", b"{}")

    monkeypatch.setattr(remote, "delete", then_a_new_claim)
    assert records.forget(HASH)
    assert remote.list(CLAIMS) == [f"{CLAIMS}new.1"]


def test_a_claim_that_is_taken_over_is_removed(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    seen = records.read(HASH)
    assert seen is not None and records._claim(seen) is not None
    monkeypatch.setattr("skein.storage.once_remote.STALE_S", -1.0)
    assert records.lose(record())
    assert remote.list(CLAIMS) == []


def test_only_the_files_that_a_record_names_are_fetched(
    tmp_path: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = DirectoryStore(tmp_path / "run-1")
    store.write_bytes("a.txt", b"a")
    store.write_bytes("d/b.txt", b"b")
    records = RemoteOnce(remote)
    records.start(record())
    outputs = {**FILE, "all": {"$folder": "d", "root": "run"}}
    assert records.finish(record(), outputs, store)
    done = records.read(HASH)
    assert done is not None
    named = sorted(remote.list(FILES))
    remote.put(f"{FILES}other/0-a.txt", b"x")
    fetched: list[str] = []
    download = remote.download

    def noted(key: str, to: Path) -> None:
        fetched.append(key)
        download(key, to)

    monkeypatch.setattr(remote, "download", noted)
    records.outputs_of(done, tmp_path / "files", "files")
    assert sorted(fetched) == named
    fetched.clear()
    skipped = once.finished(record(), {})
    assert records.outputs_of(skipped, tmp_path / "none", "none") == {} and fetched == []


def test_the_job_that_wins_removes_the_files_of_no_record(
    tmp_path: Path, remote: MemoryRoot
) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    remote.put(f"{FILES}gone/0-a.txt", b"x")
    assert records.finish(record(), FILE, _run_folder(tmp_path / "run-1"))
    [kept] = remote.list(FILES)
    assert remote.get(kept) == b"a"


def test_a_second_copy_that_fails_leaves_the_record_of_the_first(
    tmp_path: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step of the first has succeeded: without its record a new run would do it again."""
    records = RemoteOnce(remote)
    records.start(record())
    upload = remote.upload

    def then_removed(path: Path, key: str) -> None:
        upload(path, key)
        assert not records.remove(record())
        assert records.start(record(run="run-2")) is not None
        assert remote.get(key) == b"a"

    monkeypatch.setattr(remote, "upload", then_removed)
    assert records.finish(record(), FILE, _run_folder(tmp_path / "run-1"))
    now = records.read(HASH)
    assert now is not None and now.state == "done"


def test_a_job_that_failed_removes_its_own_record(remote: MemoryRoot) -> None:
    records = RemoteOnce(remote)
    records.start(record())
    assert records.remove(record()) and records.read(HASH) is None
