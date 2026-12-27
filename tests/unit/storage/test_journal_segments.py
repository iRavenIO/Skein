"""The journal on the remote side of a run (docs/09 · The journal in a remote store)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from skein.storage.journal import Journal, JournalError, JournalTaken
from skein.storage.mirror import MirroredStore
from skein.testing.stores import MemoryRoot

RUN = "20261223-101112-abcd"


def key(number: int) -> str:
    return f"{RUN}/journal/{number:08d}.jsonl"


@pytest.fixture
def remote() -> MemoryRoot:
    return MemoryRoot("memory://test")


def journal(folder: Path, remote: MemoryRoot) -> Journal:
    return Journal("journal.jsonl", MirroredStore(folder / RUN, remote, "memory://test"))


def jumps(data: bytes) -> list[int]:
    return [json.loads(line)["n"] for line in data.splitlines()]


def test_the_records_of_a_turn_are_one_segment(tmp_path: Path, remote: MemoryRoot) -> None:
    written = journal(tmp_path, remote)
    for n in range(3):
        written.append("jump", n=n)
    assert remote.objects == {}
    written.sync()
    written.sync()
    assert list(remote.objects) == [key(1)]
    written.append("jump", n=3)
    written.sync()
    assert {k: jumps(v) for k, v in remote.objects.items()} == {key(1): [0, 1, 2], key(2): [3]}
    assert b"".join(remote.objects.values()) == (tmp_path / RUN / "journal.jsonl").read_bytes()


def test_a_folder_has_no_segments(tmp_path: Path) -> None:
    written = Journal(tmp_path / "journal.jsonl")
    written.append("jump", n=1)
    written.sync()
    assert [p.name for p in tmp_path.iterdir()] == ["journal.jsonl"]
    with pytest.raises(JournalError, match="no remote side"):
        written.restore()


def test_a_new_engine_goes_on_after_the_last_segment(tmp_path: Path, remote: MemoryRoot) -> None:
    first = journal(tmp_path, remote)
    first.append("jump", n=1)
    first.sync()
    first.append("jump", n=2)  # the engine dies before it puts this one
    again = journal(tmp_path, remote)
    again.append("jump", n=3)
    again.sync()
    assert jumps(remote.objects[key(2)]) == [2, 3]


def test_the_segment_of_another_engine_stops_this_one(tmp_path: Path, remote: MemoryRoot) -> None:
    written = journal(tmp_path, remote)
    written.append("jump", n=1)
    written.sync()
    remote.put(key(2), b'{"seq": 2}\n')
    written.append("jump", n=2)
    with pytest.raises(JournalTaken, match="another engine went on with run"):
        written.sync()
    assert remote.objects[key(2)] == b'{"seq": 2}\n'


def test_a_put_that_was_sent_twice_is_no_other_engine(
    tmp_path: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    put = remote.put

    def twice(key: str, data: bytes, *, if_absent: bool = False) -> bool:
        put(key, data, if_absent=if_absent)
        return put(key, data, if_absent=if_absent)

    monkeypatch.setattr(remote, "put", twice)
    written = journal(tmp_path, remote)
    written.append("jump", n=1)
    written.sync()
    assert jumps(remote.objects[key(1)]) == [1]


def test_a_store_that_is_ahead_is_another_engine(tmp_path: Path, remote: MemoryRoot) -> None:
    one, two = journal(tmp_path / "a", remote), journal(tmp_path / "b", remote)
    one.append("jump", n=1)
    one.sync()
    two.append("jump", n=1)
    with pytest.raises(JournalTaken, match="record 1 that is not in"):
        two.sync()
    with pytest.raises(JournalTaken, match="record 1 that is not in"):
        journal(tmp_path / "c", remote).sync()


def test_a_failed_put_is_an_error_and_can_be_tried_again(
    tmp_path: Path, remote: MemoryRoot
) -> None:
    written = journal(tmp_path, remote)
    written.append("jump", n=1)
    remote.fail_next_put = True
    with pytest.raises(JournalError, match="cannot write the journal to the store"):
        written.sync()
    written.sync()
    assert jumps(remote.objects[key(1)]) == [1]


def test_restore(tmp_path: Path, remote: MemoryRoot) -> None:
    written = journal(tmp_path / "a", remote)
    for n in range(12):
        written.append("jump", n=n)
        written.sync()
    restored = journal(tmp_path / "b", remote)
    restored.restore()
    assert list(restored.read()) == list(written.read())
    restored.append("jump", n=12)
    restored.sync()
    assert jumps(remote.objects[key(13)]) == [12]


def test_a_gap_is_named(tmp_path: Path, remote: MemoryRoot) -> None:
    written = journal(tmp_path / "a", remote)
    for n in range(4):
        written.append("jump", n=n)
        written.sync()
    remote.delete(key(3))
    restored = journal(tmp_path / "b", remote)
    with pytest.raises(JournalError, match="no segment 00000003"):
        restored.restore()
    assert not (tmp_path / "b" / RUN / "journal.jsonl").exists()


@pytest.mark.parametrize("seed", range(40))
def test_a_restored_journal_equals_the_local_one(
    tmp_path: Path, remote: MemoryRoot, seed: int
) -> None:
    """Whatever the records, the turns, the failed requests and the restarts of the engine."""
    chance = random.Random(seed)
    letters = 'aé\n"\\\u2028🧵 '

    def value(depth: int = 0) -> Any:
        kind = chance.randrange(6 if depth < 2 else 4)
        if kind == 4:
            return [value(depth + 1) for _ in range(chance.randrange(3))]
        if kind == 5:
            return {str(n): value(depth + 1) for n in range(chance.randrange(3))}
        text = "".join(chance.choices(letters, k=chance.randrange(8)))
        return [None, chance.random(), chance.randrange(-9, 9), text][kind]

    written = journal(tmp_path / "a", remote)
    for _ in range(chance.randrange(1, 60)):
        what = chance.random()
        if what < 0.6:
            written.append(chance.choice(["jump", "commit", "call"]), data=value())
        elif what < 0.85:
            written.sync()
        elif what < 0.93:
            remote.fail_next_put = True
            with pytest.raises(JournalError):
                written.append("jump")
                written.sync()
        else:
            written = journal(tmp_path / "a", remote)
    written.sync()
    restored = journal(tmp_path / "b", remote)
    restored.restore()
    local = tmp_path / "a" / RUN / "journal.jsonl"
    data = (tmp_path / "b" / RUN / "journal.jsonl").read_bytes()
    assert data == (local.read_bytes() if local.exists() else b"")
    numbers = [int(k[-14:-6]) for k in sorted(remote.objects)]
    assert numbers == list(range(1, len(numbers) + 1))
