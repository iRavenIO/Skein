"""A run store with a local folder and a remote side (docs/16 · The run store)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.sdk import StoreError
from skein.storage.mirror import MirroredStore
from skein.testing.stores import MemoryRoot, MemoryStore

RUN = "20261223-101112-abcdef"


@pytest.fixture
def remote() -> MemoryRoot:
    return MemoryRoot("memory://test")


@pytest.fixture
def store(tmp_path: Path, remote: MemoryRoot) -> MirroredStore:
    return MirroredStore(tmp_path / "cache" / RUN, remote, "memory://test")


def test_a_write_is_on_both_sides(store: MirroredStore, remote: MemoryRoot) -> None:
    store.write_bytes("steps/0001-a/1/job.json", b"{}")
    assert (store.root / "steps/0001-a/1/job.json").read_bytes() == b"{}"
    assert remote.objects == {f"{RUN}/steps/0001-a/1/job.json": b"{}"}
    assert store.url == "memory://test"


def test_a_failed_put_raises(store: MirroredStore, remote: MemoryRoot) -> None:
    remote.fail_next_put = True
    with pytest.raises(StoreError, match=r"run\.json"):
        store.write_bytes("run.json", b"1")
    assert remote.objects == {}
    store.write_bytes("run.json", b"2")
    assert remote.objects == {f"{RUN}/run.json": b"2"}


def test_a_file_that_is_only_remote_is_fetched_and_kept(
    store: MirroredStore, remote: MemoryRoot
) -> None:
    remote.put(f"{RUN}/context/root.json", b"far")
    remote.put(f"{RUN}/steps/0001-a/1/out.txt", b"out")
    assert store.exists("context/root.json")
    assert store.exists("steps/0001-a")
    assert store.read_bytes("context/root.json") == b"far"
    assert store.local_path("steps/0001-a/1/out.txt").read_bytes() == b"out"
    remote.objects.clear()
    assert store.read_bytes("context/root.json") == b"far"


def test_the_path_of_a_folder_that_is_only_remote_has_its_files(
    store: MirroredStore, remote: MemoryRoot
) -> None:
    remote.put(f"{RUN}/driver-state/a/x/1", b"1")
    remote.put(f"{RUN}/driver-state/ab/2", b"2")
    folder = store.local_path("driver-state/a")
    assert (folder / "x/1").read_bytes() == b"1"
    assert not (store.root / "driver-state/ab").exists()


def test_the_local_file_wins(store: MirroredStore, remote: MemoryRoot) -> None:
    store.write_bytes("a", b"local")
    remote.put(f"{RUN}/a", b"other")
    assert store.read_bytes("a") == b"local"
    store.bring(["a"])
    assert store.read_bytes("a") == b"local"
    store.forget_local("a")
    assert store.read_bytes("a") == b"other"


def test_what_is_nowhere(store: MirroredStore) -> None:
    assert not store.exists("no")
    with pytest.raises(FileNotFoundError, match="no is not in the run"):
        store.read_bytes("no")
    assert not store.local_path("no").exists()
    store.bring(["no"])
    store.publish("no")
    store.forget_local("no")


def test_the_list_has_both_sides(store: MirroredStore, remote: MemoryRoot) -> None:
    store.write_bytes("steps/1/a", b"")
    remote.put(f"{RUN}/steps/2/b", b"")
    remote.put(f"{RUN}-other/steps/3/c", b"")
    assert store.list() == ["steps/1/a", "steps/2/b"]
    assert store.list("steps/2") == ["steps/2/b"]
    assert store.list("none") == []


def test_fetch_and_push_move_files_between_a_folder_and_the_remote_side(
    store: MirroredStore, remote: MemoryRoot, tmp_path: Path
) -> None:
    remote.put(f"{RUN}/steps/1/a", b"a")
    remote.put(f"{RUN}/steps/2/b", b"b")
    store.fetch(["steps/1", "steps/2/b"], tmp_path / "T")
    assert (tmp_path / "T/steps/1/a").read_bytes() == b"a"
    assert (tmp_path / "T/steps/2/b").read_bytes() == b"b"
    assert not store.root.exists()
    (tmp_path / "T/steps/2/new").write_bytes(b"n")
    store.push(tmp_path / "T/steps/2", "steps/9")
    assert remote.get(f"{RUN}/steps/9/new") == b"n"
    assert not store.root.exists()


def test_publish_sends_what_a_step_wrote_once(store: MirroredStore, remote: MemoryRoot) -> None:
    folder = store.root / "steps/1/files"
    folder.mkdir(parents=True)
    (folder / "a").write_bytes(b"1")
    store.publish("steps/1")
    assert remote.objects == {f"{RUN}/steps/1/files/a": b"1"}
    remote.objects.clear()
    store.publish("steps/1")
    assert remote.objects == {}
    (folder / "a").write_bytes(b"22")
    store.publish("steps/1/files/a")
    assert remote.objects == {f"{RUN}/steps/1/files/a": b"22"}


def test_a_failed_publish_raises(store: MirroredStore, remote: MemoryRoot) -> None:
    store.root.mkdir(parents=True)
    (store.root / "a").write_bytes(b"1")
    remote.fail_next_put = "/a"
    with pytest.raises(StoreError):
        store.publish("a")
    store.publish("a")
    assert remote.objects == {f"{RUN}/a": b"1"}


def test_the_journal_file_and_the_lock_file_stay_local(
    store: MirroredStore, remote: MemoryRoot
) -> None:
    store.write_bytes("journal.jsonl", b"")
    store.write_bytes("lock", b"")
    store.publish("")
    assert remote.objects == {}
    assert store.exists("lock")


@pytest.mark.parametrize("path", ["../x", "/etc/passwd"])
def test_a_path_outside_the_run_is_refused(store: MirroredStore, path: str) -> None:
    for action in (store.read_bytes, store.exists, store.local_path, store.publish):
        with pytest.raises(ValueError, match="inside the run"):
            action(path)


def test_a_clone_is_sent(store: MirroredStore, remote: MemoryRoot, tmp_path: Path) -> None:
    source = tmp_path / "data.csv"
    source.write_bytes(b"x")
    if store.clone(source, "steps/1/snapshot") is not None:
        assert remote.get(f"{RUN}/steps/1/snapshot") == b"x"


STEP = '''from skein import Result, when


@when("a file is written")
def write(ctx):
    """Write."""
    (ctx.workdir / "out.txt").write_text("hi")
    return Result(0)
'''
PROJECT = {
    "skein.toml": '[store]\nurl = "memory://layout"\ncache = "local"\n',
    "flows/f.skein": "FLOW: f\n  WHEN a file is written\n",
    "steps/s.py": STEP,
}


def project(root: Path) -> Skein:
    for name, text in PROJECT.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return Skein(root)


@pytest.mark.own_executor
def test_the_keys_of_a_run_are_its_files(tmp_path: Path) -> None:
    MemoryStore.roots.pop("memory://layout", None)
    run = project(tmp_path).run("flows/f.skein", executor="inline")
    assert run.status == "passed", run.problems or run.failure
    assert run.id is not None
    folder = tmp_path / "local" / run.id
    assert run.dir == folder.resolve()
    objects = MemoryStore.root("memory://layout").objects
    files = {
        f"{run.id}/{p.relative_to(folder).as_posix()}": p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and p.name not in ("journal.jsonl", "lock")
    }
    assert files.items() <= objects.items()
    assert json.loads(objects[f"{run.id}/run.json"])["status"] == "passed"
    assert any(key.endswith("/files/out.txt") for key in objects)
    assert not (tmp_path / ".runs").exists()


def test_the_folder_given_for_the_runs_replaces_the_store(tmp_path: Path) -> None:
    project(tmp_path)
    sk = Skein(tmp_path, runs=tmp_path / "here")
    assert sk.runs_dir() == tmp_path / "here"
    assert "memory://layout" not in sk.store_url
