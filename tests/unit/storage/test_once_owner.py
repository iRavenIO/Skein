"""Who may change a record of ONCE, in a folder and in a remote store (docs/09 · Once records)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from skein.api import once as person
from skein.storage import once
from skein.storage.once import LocalOnce, OnceRecord
from skein.storage.once_remote import Records, RemoteOnce
from skein.storage.store import DirectoryStore
from skein.testing.stores import MemoryRoot
from tests.unit.storage.test_once import KEY, record

HASH = once.key_hash(KEY)
MINE, OTHER = record(), record(run="run-2")
FILE = {"file": {"$file": "a.txt", "root": "run"}}


@pytest.fixture(params=["folder", "remote", "remote without conditions"])
def place(request: pytest.FixtureRequest, tmp_path: Path) -> Records:
    if request.param == "folder":
        return LocalOnce(tmp_path / "once")
    remote = MemoryRoot("memory://owner")
    remote.conditional = request.param == "remote"
    return RemoteOnce(remote)


@pytest.fixture
def store(tmp_path: Path) -> DirectoryStore:
    found = DirectoryStore(tmp_path / "run-1")
    found.write_bytes("a.txt", b"a")
    return found


CHANGES: dict[str, Callable[[Records, OnceRecord], bool]] = {
    "finish": lambda place, one: place.finish(one, {"n": 2}),
    "lose": lambda place, one: place.lose(one),
    "remove": lambda place, one: place.remove(one),
}


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("state", ["started", "lost", "done"])
def test_a_job_changes_no_record_of_another(place: Records, change: str, state: str) -> None:
    place.start(OTHER)
    if state == "lost":
        place.lose(OTHER)
    elif state == "done":
        place.finish(OTHER, {})
    before = place.read(HASH)
    assert not CHANGES[change](place, MINE)
    assert before is not None and place.read(HASH) == before


@pytest.mark.parametrize("change", CHANGES)
def test_a_job_changes_its_own(place: Records, change: str) -> None:
    place.start(MINE)
    assert CHANGES[change](place, MINE)
    now = place.read(HASH)
    found = None if now is None else now.shown_state
    assert found == {"finish": "done", "lose": "lost", "remove": None}[change]


def test_what_is_done_keeps_its_files(
    place: Records, store: DirectoryStore, tmp_path: Path
) -> None:
    """Neither a late change nor one that saw an older record takes the outputs away."""
    place.start(MINE)
    seen = place.read(HASH)
    assert place.finish(MINE, FILE, store)
    done = place.read(HASH)
    assert done is not None and not place.finish(MINE, {}, may=lambda now: now == seen)
    assert not place.finish(OTHER, {})
    assert not place.lose(MINE)
    assert place.read(HASH) == done
    given = place.outputs_of(done, tmp_path / "new/files", "files")
    assert (tmp_path / "new" / given["file"]["$file"]).read_bytes() == b"a"


def test_of_many_that_settle_a_lost_answer_one_wins(tmp_path: Path) -> None:
    """One frees the record and a new job starts it: whoever saw the old one leaves the new one."""
    remote = MemoryRoot("memory://many")
    remote.delay = 0.001  # so that the requests of the jobs mix
    for place in (LocalOnce(tmp_path / "once"), RemoteOnce(remote)):
        place.start(MINE)
        place.lose(MINE)
        lost = place.read(HASH)

        def free(number: int, place: Records = place, lost: Any = lost) -> bool:
            gone = place.remove(lost, lambda current: current == lost)  # as the worker does
            return gone and place.start(OTHER) is None

        with ThreadPoolExecutor(8) as pool:
            assert list(pool.map(free, range(24))).count(True) == 1
        now = place.read(HASH)
        assert now is not None and now.is_of(OTHER) and not now.lost
    assert list(remote.objects) == [f"once/{HASH}.json"]  # no claim is left


def test_a_record_that_changes_between_the_reading_and_the_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    remote = MemoryRoot("memory://between")
    place = RemoteOnce(remote)
    place.start(MINE)
    place.lose(MINE)
    put = remote.put

    def late(key: str, data: bytes, *, if_absent: bool = False) -> bool:
        if ".claims/" in key:  # the record is freed, and a new job starts, just before the claim
            monkeypatch.setattr(remote, "put", put)
            place.forget(HASH)
            place.start(OTHER)
        return put(key, data, if_absent=if_absent)

    monkeypatch.setattr(remote, "put", late)
    assert not place.finish(record(run="run-3"), {}, may=lambda now: now is not None)
    now = place.read(HASH)
    assert now is not None and now.is_of(OTHER) and now.state == "started"


def test_the_claim_of_a_job_that_is_gone_is_taken_over(monkeypatch: pytest.MonkeyPatch) -> None:
    remote = MemoryRoot("memory://gone")
    place = RemoteOnce(remote)
    place.start(MINE)
    place.lose(MINE)
    remote.fail_next_put = f"{HASH}.json"  # the store refuses the write behind the claim
    monkeypatch.setattr(remote, "delete", lambda key: None)
    with pytest.raises(OSError):
        place.finish(OTHER, {}, may=lambda now: True)
    monkeypatch.undo()
    assert not place.finish(OTHER, {}, may=lambda now: True)
    monkeypatch.setattr("skein.storage.once_remote.STALE_S", -1.0)
    assert place.finish(OTHER, {}, may=lambda now: True)
    found = place.read(HASH)
    assert found is not None and found.state == "done"


def test_a_record_that_a_person_removed_is_written_by_its_job(place: Records) -> None:
    place.start(MINE)
    place.forget(HASH)
    assert place.finish(MINE, {"n": 1}, DirectoryStore(Path("nowhere")))
    now = place.read(HASH)
    assert now is not None and now == dataclasses.replace(
        MINE, state="done", outputs={"n": 1}, at=now.at
    )


@pytest.mark.parametrize("outputs", [{"n": 1}, FILE], ids=["a value", "a file"])
def test_the_outputs_win_over_done_by_a_person(
    place: Records, store: DirectoryStore, outputs: dict[str, Any]
) -> None:
    place.start(MINE)
    assert person.done(place, HASH[:12], KEY[0])
    assert place.finish(MINE, outputs, store)
    now = place.read(HASH)
    assert now is not None and now.state == "done" and not now.skipped
    assert set(now.outputs) == set(outputs)


def test_done_by_a_person_is_not_written_over_by_another(place: Records) -> None:
    place.start(OTHER)
    assert person.done(place, HASH[:12], KEY[0])
    before = place.read(HASH)
    assert not place.finish(MINE, {"n": 1}, DirectoryStore(Path("nowhere")))
    assert place.read(HASH) == before


def test_what_is_done_with_outputs_stays(place: Records, store: DirectoryStore) -> None:
    place.start(MINE)
    assert place.finish(MINE, FILE, store)
    done = place.read(HASH)
    assert not place.finish(MINE, {"n": 2}, store)
    assert place.read(HASH) == done


def test_forgotten_while_a_folder_gets_the_files(
    store: DirectoryStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job writes no record, and leaves no file."""
    place = LocalOnce(tmp_path / "once")
    keep = once.keep_files

    def then_forget(*args: Any) -> dict[str, Any]:
        kept = keep(*args)
        place.forget(HASH)
        return kept

    place.start(MINE)
    monkeypatch.setattr(once, "keep_files", then_forget)
    assert not place.finish(MINE, FILE, store)
    assert place.read(HASH) is None and list(place.root.iterdir()) == []


@pytest.mark.parametrize("may", [None, lambda now: True], ids=["the owner", "with a may"])
def test_a_job_that_failed_leaves_what_a_person_said(place: Records, may: once.May | None) -> None:
    place.start(MINE)
    assert person.done(place, HASH[:12], KEY[0])
    before = place.read(HASH)
    assert not place.remove(MINE, may)
    assert before is not None and place.read(HASH) == before


@pytest.mark.parametrize("change", ["lost", "started again"])
def test_a_folder_record_that_changes_while_the_files_are_copied(
    store: DirectoryStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """A second copy of the job changed it: the first writes nothing over that."""
    place = LocalOnce(tmp_path / "once")
    keep = once.keep_files

    def then_changed(*args: Any) -> dict[str, Any]:
        kept = keep(*args)
        if change == "lost":
            place.lose(MINE)
        else:
            place.forget(HASH)
            place.start(MINE)
        return kept

    place.start(MINE)
    monkeypatch.setattr(once, "keep_files", then_changed)
    assert not place.finish(MINE, FILE, store)
    now = place.read(HASH)
    assert now is not None and now.state == "started"
    assert [path.name for path in place.root.iterdir()] == [f"{HASH}.json"]


def test_done_by_a_person_while_a_folder_gets_the_files(
    store: DirectoryStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = LocalOnce(tmp_path / "once")
    keep = once.keep_files

    def then_done(*args: Any) -> dict[str, Any]:
        monkeypatch.setattr(once, "keep_files", keep)  # the person's command keeps none
        kept = keep(*args)
        assert person.done(place, HASH[:12], KEY[0])
        return kept

    place.start(MINE)
    monkeypatch.setattr(once, "keep_files", then_done)
    assert place.finish(MINE, FILE, store)
    now = place.read(HASH)
    assert now is not None and set(now.outputs) == {"file"} and not now.skipped
