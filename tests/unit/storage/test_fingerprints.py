import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from skein.storage import fingerprints
from skein.storage.fingerprints import Fingerprints, content_hash, fingerprint


@pytest.fixture
def data(tmp_path: Path) -> Path:
    path = tmp_path / "a.bin"
    path.write_bytes(b"abc")
    return path


@pytest.fixture
def reads(data: Path, monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Each time the data file is opened."""
    found: list[Path] = []
    real = Path.open

    def counted(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == data and args[:1] == ("rb",):
            found.append(self)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted)
    return found


def test_an_unchanged_file_is_read_once(tmp_path: Path, data: Path, reads: list[Path]) -> None:
    store = tmp_path / "cache/f.jsonl"
    want = hashlib.sha256(b"abc").hexdigest()
    first = Fingerprints(store)
    assert [first.sha256_of(data), first.sha256_of(data)] == [want, want]
    assert Fingerprints(store).sha256_of(data) == want
    assert len(reads) == 1


def test_a_touched_file_is_read_again(tmp_path: Path, data: Path, reads: list[Path]) -> None:
    known = Fingerprints(tmp_path / "f.jsonl")
    first = known.sha256_of(data)
    os.utime(data, ns=(1, 1))
    assert known.sha256_of(data) == first
    assert len(reads) == 2


def test_rehash_reads_it_again(tmp_path: Path, data: Path, reads: list[Path]) -> None:
    store = tmp_path / "f.jsonl"
    Fingerprints(store).sha256_of(data)
    before = data.stat()
    data.write_bytes(b"abd")
    os.utime(data, ns=(before.st_atime_ns, before.st_mtime_ns))
    want = hashlib.sha256(b"abd").hexdigest()
    assert Fingerprints(store).sha256_of(data) != want
    assert Fingerprints(store, rehash=True).sha256_of(data) == want
    assert Fingerprints(store).sha256_of(data) == want  # the last line wins
    assert len(reads) == 2


def test_a_broken_line_is_passed_over(tmp_path: Path, data: Path) -> None:
    store = tmp_path / "f.jsonl"
    store.write_text('{"path": "x"\n[]\n{"path": "y"}\n')
    assert Fingerprints(store).sha256_of(data) == hashlib.sha256(b"abc").hexdigest()


def test_a_long_store_is_compacted(
    tmp_path: Path, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fingerprints, "MAX_LINES", 6)
    store = tmp_path / "f.jsonl"
    gone = {"path": "/gone", "size": 1, "mtime_ns": 1, "sha256": "x"}
    store.write_text((json.dumps(gone) + "\n") * 6)
    want = Fingerprints(store).sha256_of(data)
    lines = [json.loads(line) for line in store.read_text().splitlines()]
    assert [(line["path"], line["sha256"]) for line in lines] == [(str(data), want)]


def test_a_store_that_cannot_be_written(tmp_path: Path, data: Path) -> None:
    (tmp_path / "file").write_text("")
    assert Fingerprints(tmp_path / "file/f.jsonl").sha256_of(data)


def test_a_carried_hash_holds_until_the_file_changes(
    tmp_path: Path, data: Path, reads: list[Path]
) -> None:
    known = Fingerprints(tmp_path / "f.jsonl")
    value = {"$file": str(data), "root": "abs", **fingerprint(data, known)}
    assert content_hash(value, data, known) == value["sha256"] and len(reads) == 1
    data.write_bytes(b"changed")
    assert content_hash(value, data, known) == hashlib.sha256(b"changed").hexdigest()
