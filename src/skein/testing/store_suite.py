"""`store_contract`: what every `RemoteRoot` must do (docs/18 · Store packages)."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from skein.model.stores import RemoteRoot
from skein.storage.once import OnceRecord, key_hash
from skein.storage.once_remote import RemoteOnce

LARGE = 17 * 1024 * 1024  # more than one part of a usual upload in parts
ODD_KEYS = (
    "a b/c d.txt",
    "ü/日本.txt",
    "100%/a%20b.txt",
    "plus+and&equals=.txt",
    "hash#question?.txt",
    "quote'and\"double.txt",
    "dots../..a/.hidden",
    "back\\slash.txt",
    "(round) [square] {curly}~!@$,;:.txt",
)


def store_contract(make_root: Callable[[], RemoteRoot]) -> type:
    """A test class for the roots that `make_root` opens. All of them have the same place in the
    store. The tests write below a prefix of their own and delete what they wrote."""

    class Contract:
        @pytest.fixture
        def root(self) -> Iterator[RemoteRoot]:
            yield make_root()

        @pytest.fixture
        def prefix(self, root: RemoteRoot) -> Iterator[str]:
            prefix = f"skein-contract-{uuid4().hex[:12]}/"
            yield prefix
            for key in root.list(prefix):
                root.delete(key)

        def test_what_is_put_is_there(self, root: RemoteRoot, prefix: str) -> None:
            key, data = f"{prefix}a.bin", bytes(range(256))
            assert root.put(key, data) is True
            assert root.get(key) == data
            assert make_root().get(key) == data
            assert root.put(key, b"") is True
            assert root.get(key) == b""

        def test_a_key_that_is_not_there(
            self, root: RemoteRoot, prefix: str, tmp_path: Path
        ) -> None:
            root.put(f"{prefix}folder/a", b"a")
            for key in (f"{prefix}none", f"{prefix}folder", f"{prefix}folder/a/b"):
                with pytest.raises(KeyError):
                    root.get(key)
            with pytest.raises(KeyError):
                root.download(f"{prefix}none", tmp_path / "none")
            root.delete(f"{prefix}none")

        def test_a_put_on_a_condition(self, root: RemoteRoot, prefix: str) -> None:
            """Only where `conditional` promises it: some stores ignore the condition."""
            assert isinstance(root.conditional, bool)
            if not root.conditional:
                return
            key = f"{prefix}once"
            assert root.put(key, b"first", if_absent=True) is True
            assert root.put(key, b"second", if_absent=True) is False
            assert root.get(key) == b"first"
            assert root.put(key, b"third") is True
            root.delete(key)
            assert root.put(key, b"fourth", if_absent=True) is True

        def test_one_of_many_wins_the_condition(self, root: RemoteRoot, prefix: str) -> None:
            """Only where `conditional` promises it."""
            roots = [make_root() for _ in range(8)]
            for number in range(5):
                key = f"{prefix}race-{number}"

                def put(index: int, key: str = key) -> bool:
                    return roots[index].put(key, b"%d" % index, if_absent=True)

                with ThreadPoolExecutor(len(roots)) as pool:
                    won = list(pool.map(put, range(len(roots))))
                if root.conditional:
                    assert won.count(True) == 1
                    assert root.get(key) == b"%d" % won.index(True)

        def test_the_records_of_once(self, root: RemoteRoot, prefix: str) -> None:
            """The marks `lost` and `skipped` come back, and only the owner of a record or one of
            those that settle a lost answer changes it (docs/09 · Once records)."""
            key = ("contract", "flow", "line", prefix)
            mine = OnceRecord(key, "started", "run-1", 1, job="run-1/1/run/1", hash=key_hash(key))
            other = replace(mine, run="run-2", job="run-2/1/run/1", skipped=True)
            records, again = RemoteOnce(root), RemoteOnce(make_root())
            try:
                assert records.start(mine) is None
                found = again.start(other)
                assert found is not None and found.is_of(mine) and not found.lost
                assert not again.finish(other, {}) and not again.remove(other)
                assert records.lose(mine)
                found = again.read(mine.hash)
                assert found is not None and (found.state, found.lost) == ("started", True)
                assert again.finish(other, {}, may=lambda now: now == found)
                assert not records.finish(mine, {}, may=lambda now: now == found)
                done = records.read(mine.hash)
                assert done is not None and done.is_of(other)
                assert (done.state, done.lost, done.skipped) == ("done", False, True)
            finally:
                records.forget(mine.hash)
            assert root.list(f"once/{mine.hash}") == []

        def test_the_list_is_in_order(self, root: RemoteRoot, prefix: str) -> None:
            names = ["b", "a/2", "a/10", "a/1", "a.txt", "ab", "B", "z/y/x"]
            for name in names:
                root.put(prefix + name, b"x")
            assert root.list(prefix) == sorted(prefix + name for name in names)
            assert root.list(f"{prefix}a/") == [f"{prefix}a/1", f"{prefix}a/10", f"{prefix}a/2"]
            assert root.list(f"{prefix}a") == sorted(
                prefix + name for name in names if name.startswith("a")
            )
            assert root.list(f"{prefix}none") == []

        def test_a_list_of_more_than_one_page(self, root: RemoteRoot, prefix: str) -> None:
            keys = [f"{prefix}{number:05}" for number in range(1100)]
            with ThreadPoolExecutor(16) as pool:
                list(pool.map(lambda key: root.put(key, b""), keys))
            assert root.list(prefix) == keys
            with ThreadPoolExecutor(16) as pool:
                list(pool.map(root.delete, keys))
            assert root.list(prefix) == []

        def test_a_deleted_key_is_gone(self, root: RemoteRoot, prefix: str) -> None:
            root.put(f"{prefix}a", b"a")
            root.put(f"{prefix}ab", b"b")
            root.delete(f"{prefix}a")
            with pytest.raises(KeyError):
                root.get(f"{prefix}a")
            assert root.list(prefix) == [f"{prefix}ab"]

        @pytest.mark.parametrize("name", ODD_KEYS)
        def test_keys_with_odd_characters(
            self, root: RemoteRoot, prefix: str, name: str, tmp_path: Path
        ) -> None:
            key = prefix + name
            root.put(key, b"odd")
            assert root.get(key) == b"odd" and root.list(prefix) == [key]
            root.download(key, tmp_path / "file")
            root.upload(tmp_path / "file", key)
            assert (tmp_path / "file").read_bytes() == b"odd" == root.get(key)
            root.delete(key)
            assert root.list(prefix) == []

        def test_a_large_file(self, root: RemoteRoot, prefix: str, tmp_path: Path) -> None:
            source, target = tmp_path / "source", tmp_path / "target"
            block = os.urandom(1024 * 1024)
            with source.open("wb") as stream:
                for number in range(LARGE // len(block)):
                    stream.write(number.to_bytes(4, "big") + block[4:])
                stream.write(b"end")
            root.upload(source, f"{prefix}large")
            target.write_bytes(b"what was there")
            root.download(f"{prefix}large", target)
            assert target.stat().st_size == source.stat().st_size
            assert _digest(target) == _digest(source)
            root.upload(target, f"{prefix}large")  # replaces it

        def test_an_empty_file(self, root: RemoteRoot, prefix: str, tmp_path: Path) -> None:
            (tmp_path / "empty").write_bytes(b"")
            root.upload(tmp_path / "empty", f"{prefix}empty")
            root.download(f"{prefix}empty", tmp_path / "copy")
            assert (tmp_path / "copy").read_bytes() == b"" == root.get(f"{prefix}empty")

    Contract.__name__ = Contract.__qualname__ = "TestStoreContract"
    return Contract


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
