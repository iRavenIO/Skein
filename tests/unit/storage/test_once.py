"""The records of ONCE: one file per key, in the root of the run store (docs/09)."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from skein.storage import once
from skein.storage.once import OnceRecord
from skein.storage.store import DirectoryStore

KEY = ("project", "flow", "line", "value")


def record(attempt: int = 1, run: str = "run-1", key: tuple[str, ...] = KEY) -> OnceRecord:
    job = f"{run}/1/run/{attempt}"
    return OnceRecord(key, once.STARTED, run, attempt, job=job, hash=once.key_hash(key))


def test_the_root_is_beside_the_run_folders(tmp_path: Path) -> None:
    assert once.once_root(DirectoryStore(tmp_path / "runs/run-1")) == tmp_path / "runs/once"


def test_the_file_is_that_of_the_contract(tmp_path: Path) -> None:
    assert once.start(tmp_path, record()) is None
    (path,) = tmp_path.iterdir()
    assert path.name == f"{once.key_hash(KEY)}.json"
    data = json.loads(path.read_text())
    assert data.pop("at").endswith("+00:00")
    assert data == {
        "key": list(KEY),
        "state": "started",
        "run": "run-1",
        "attempt": 1,
        "outputs": {},
        "job": "run-1/1/run/1",
    }


def test_a_second_start_gives_the_record_that_is_there(tmp_path: Path) -> None:
    once.start(tmp_path, record())
    before = once.start(tmp_path, record(run="run-2"))
    assert before is not None and (before.run, before.state) == ("run-1", "started")
    assert len(list(tmp_path.iterdir())) == 1


def test_of_many_jobs_at_the_same_time_one_starts(tmp_path: Path) -> None:
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda n: once.start(tmp_path, record(run=f"r{n}")), range(40)))
    assert found.count(None) == 1


def test_without_hard_links_one_starts_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> None:
        raise PermissionError("no links here")

    monkeypatch.setattr(os, "link", refuse)
    assert once.start(tmp_path, record()) is None
    before = once.start(tmp_path, record(run="run-2"))
    assert before is not None and before.run == "run-1"


def test_done_keeps_the_outputs_and_their_files(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path / "runs/run-1")
    folder = tmp_path / "runs/run-1/steps/files"
    (folder / "tree/deep").mkdir(parents=True)
    (folder / "a.txt").write_text("a")
    (folder / "tree/deep/b.txt").write_text("b")
    outputs = {
        "n": 1,
        "file": {"$file": "steps/files/a.txt", "root": "run"},
        "same": [{"$file": "steps/files/a.txt", "root": "run"}],
        "tree": {"$folder": "steps/files/tree", "root": "run"},
        "rows": {
            "$type": "Rows",
            "source": "steps/files/a.txt",
            "root": "run",
            "index": {"$file": "steps/files/a.txt", "root": "run"},
        },
        "mine": {"$file": "data/x.csv", "root": "project"},
    }
    root = once.once_root(store)
    once.start(root, record())
    once.finish(root, record(), outputs, store)
    found = once.read_record(root, once.key_hash(KEY))
    assert found is not None and found.state == "done"
    (tmp_path / "runs/run-1").rename(tmp_path / "gone")
    work = tmp_path / "runs/run-2/work"
    given = once.outputs_of(root, found, work, "work")
    assert given["n"] == 1 and given["mine"] == outputs["mine"]
    assert (tmp_path / "runs/run-2" / given["file"]["$file"]).read_text() == "a"
    assert given["file"]["root"] == "run"
    assert (tmp_path / "runs/run-2" / given["tree"]["$folder"] / "deep/b.txt").read_text() == "b"
    assert (tmp_path / "runs/run-2" / given["rows"]["source"]).read_text() == "a"
    assert (tmp_path / "runs/run-2" / given["rows"]["index"]["$file"]).read_text() == "a"
    assert once.forget(root, found.hash) and list(root.iterdir()) == []
    assert not once.forget(root, found.hash)


def test_a_broken_record_is_no_empty_record(tmp_path: Path) -> None:
    once.start(tmp_path, record())
    path = next(tmp_path.iterdir())
    path.write_text("{")
    with pytest.raises(ValueError, match="cannot be read"):
        once.start(tmp_path, record(run="run-2"))
    assert once.list_records(tmp_path) == []


def test_the_list_is_in_the_order_of_time(tmp_path: Path) -> None:
    keys = [(*KEY[:3], str(n)) for n in range(5)]
    for key in keys:
        once.start(tmp_path, record(key=key))
    assert [found.key for found in once.list_records(tmp_path)] == keys
    assert once.list_records(tmp_path / "absent") == []


def test_the_text_of_a_value() -> None:
    assert once.value_text("a b") == "a b"
    assert once.value_text(3) == "3" == once.value_text("3")
    assert once.value_text(0) == "0" and once.value_text(False) == "false"
    assert once.value_text({"b": 1, "a": "é"}) == '{"a":"é","b":1}'
    nothing: list[object] = [None, "", [], {}]
    for empty in nothing:
        with pytest.raises(ValueError, match="empty"):
            once.value_text(empty)


def test_a_file_or_a_row_is_not_plain() -> None:
    assert once.is_plain({"a": [1, {"b": None}]})
    assert not once.is_plain({"a": [{"$file": "x"}]}) and not once.is_plain({"$row": {}})
