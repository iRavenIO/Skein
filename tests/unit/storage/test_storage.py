import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from skein.model.context import RunContext
from skein.storage.journal import Journal, JournalError
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.lock import RunLock, RunLocked
from skein.storage.snapshots import write_snapshot
from skein.storage.store import DirectoryStore, open_store


def test_layout_paths(tmp_path: Path) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    assert layout.run_json == "run.json"
    assert layout.plan_json == "plan.json"
    assert layout.journal == "journal.jsonl"
    assert layout.core_log == "skein.log"
    assert layout.lock == "lock"
    assert layout.context_snapshot("root/4.2") == "context/root.4.2.json"
    assert layout.step_dir(3, "classify") == "steps/0003-classify"
    assert layout.attempt_dir(3, "classify", 2) == "steps/0003-classify/attempt-2"
    assert layout.hook_dir(3, "classify", "cleanup") == "steps/0003-classify/cleanup"
    assert layout.files_dir(3, "classify") == "steps/0003-classify/files"
    assert layout.driver_state("model") == "driver-state/model"
    assert layout.job_json("steps/0003-classify/attempt-2").endswith("/job.json")
    assert layout.result_json("attempt-1") == "attempt-1/result.json"
    assert layout.step_log("attempt-1") == "attempt-1/step.log"
    assert re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}", new_run_id())


def test_store_round_trip_and_copies(tmp_path: Path) -> None:
    store = open_store(f"file://{tmp_path}/runs", "run-1")
    store.write_bytes("steps/a/inputs/data.txt", b"hello")
    assert store.read_bytes("steps/a/inputs/data.txt") == b"hello"
    assert store.exists("steps/a") and not store.exists("missing")
    assert store.list("steps") == ["steps/a/inputs/data.txt"]
    assert store.local_path("run.json") == tmp_path / "runs/run-1/run.json"
    destination = tmp_path / "fetched"
    store.fetch(["steps/a"], destination)
    assert (destination / "steps/a/inputs/data.txt").read_bytes() == b"hello"
    store.push(destination, "copied")
    assert store.read_bytes("copied/steps/a/inputs/data.txt") == b"hello"
    store.fetch(["steps"], store.root)
    store.push(store.root / "steps", "steps")


@pytest.mark.parametrize("path", ["../escape", "/absolute", "a/../../escape"])
def test_store_rejects_outside_paths(tmp_path: Path, path: str) -> None:
    store = DirectoryStore(tmp_path)
    with pytest.raises(ValueError, match="inside the run"):
        store.write_bytes(path, b"bad")


def test_store_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "run"
    root.mkdir()
    (root / "outside").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        DirectoryStore(root).read_bytes("outside/data.txt")


def test_failed_atomic_replace_keeps_previous_value(tmp_path: Path, monkeypatch: Any) -> None:
    store = DirectoryStore(tmp_path)
    store.write_bytes("run.json", b'{"status":"running"}')

    def fail(*args: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("skein.storage.store.os.replace", fail)
    with pytest.raises(OSError, match="disk full"):
        store.write_bytes("run.json", b'{"status":"passed"}')
    assert store.read_bytes("run.json") == b'{"status":"running"}'
    assert store.list() == ["run.json"]


def test_journal_append_read_and_reopen(tmp_path: Path, monkeypatch: Any) -> None:
    calls = []
    real = os.fsync

    def fsync(fd: int) -> None:
        calls.append(fd)
        real(fd)

    monkeypatch.setattr("skein.storage.journal.os.fsync", fsync)
    path = tmp_path / "journal.jsonl"
    journal = Journal(path)
    journal.append("run.started", plan_hash="abc")
    journal.append("commit", frame="root", version=2, outputs={"value": 42})
    records = list(journal.read())
    assert [record["seq"] for record in records] == [1, 2]
    assert records[0]["type"] == "run.started" and records[0]["plan_hash"] == "abc"
    assert records[1]["outputs"] == {"value": 42}
    assert all(record["ts"] for record in records) and len(calls) == 2
    reopened = Journal(path)
    reopened.append("run.finished", status="passed")
    assert list(reopened.read())[-1]["seq"] == 3


def test_journal_ignores_and_repairs_partial_tail(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path)
    journal = Journal("journal.jsonl", store)
    journal.append("run.started")
    store.write_bytes("journal.jsonl", store.read_bytes("journal.jsonl") + b'{"seq": 2')
    recovered = Journal("journal.jsonl", store)
    assert len(list(recovered.read())) == 1
    recovered.append("run.finished", status="passed")
    assert [record["seq"] for record in recovered.read()] == [1, 2]


def test_journal_does_not_ignore_corrupt_complete_records(tmp_path: Path) -> None:
    path = tmp_path / "journal.jsonl"
    path.write_bytes(b"not json\n")
    with pytest.raises(JournalError, match="cannot read"):
        Journal(path)


def test_journal_write_failure(tmp_path: Path, monkeypatch: Any) -> None:
    journal = Journal(tmp_path / "journal.jsonl")

    def fail(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("skein.storage.journal.os.fsync", fail)
    with pytest.raises(JournalError, match="disk full"):
        journal.append("attempt.started", job_id="run/1/run/1")
    assert journal.seq == 0
    with pytest.raises(ValueError, match="unknown"):
        journal.append("not.a.record")


def test_snapshot_replaces_latest_frame_version(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path)
    layout = RunLayout("run-1", store)
    ctx = RunContext("run-1", frame="root/4.2")
    path = write_snapshot(layout, ctx)
    write_snapshot(layout, ctx.commit("score", {"value": 8}))
    data = json.loads(store.read_bytes(path))
    assert data["version"] == 2 and data["outputs"]["score"] == {"value": 8}
    assert store.list("context") == ["context/root.4.2.json"]


def test_lock_acquire_refuse_and_release(tmp_path: Path) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    with RunLock(layout):
        assert (tmp_path / "lock").read_text() == str(os.getpid())
        with pytest.raises(RunLocked):
            RunLock(layout).acquire()
    assert not (tmp_path / "lock").exists()
    with RunLock(layout):
        pass


def test_an_empty_lock_file_is_taken_over(tmp_path: Path) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    path = tmp_path / "lock"
    path.write_text("")
    with RunLock(layout):
        assert path.read_text() == str(os.getpid())
    assert not path.exists()


@pytest.mark.parametrize("content", ["garbage", "123456789", "\x00"])
def test_flock_decides_not_the_pid_in_the_file(tmp_path: Path, content: str) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    path = tmp_path / "lock"
    path.write_text(content)
    with RunLock(layout):
        assert path.read_text() == str(os.getpid())


def test_a_live_pid_in_the_file_does_not_block_a_free_lock(tmp_path: Path) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    path = tmp_path / "lock"
    path.write_text(str(os.getppid()))
    with RunLock(layout):
        assert path.read_text() == str(os.getpid())


def test_a_refused_lock_names_the_pid_only_when_it_is_valid(tmp_path: Path) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    with RunLock(layout):
        with pytest.raises(RunLocked, match=f"process {os.getpid()}"):
            RunLock(layout).acquire()
        (tmp_path / "lock").write_text("")
        with pytest.raises(RunLocked) as raised:
            RunLock(layout).acquire()
        assert "process" not in str(raised.value)


def test_lock_releases_when_body_raises(tmp_path: Path) -> None:
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    with pytest.raises(RuntimeError), RunLock(layout):
        raise RuntimeError("test")
    assert not (tmp_path / "lock").exists()


def test_invalid_layout_names_and_store_urls(tmp_path: Path) -> None:
    for url in ("https://example.com", "file://"):
        with pytest.raises(ValueError):
            open_store(url, "run-1")
    for run_id in ("", "../run", "/run"):
        with pytest.raises(ValueError):
            open_store(f"file://{tmp_path}", run_id)
    layout = RunLayout("run-1", DirectoryStore(tmp_path))
    with pytest.raises(ValueError):
        layout.step_dir(1, "../bad")
    with pytest.raises(ValueError):
        layout.context_snapshot("root/../bad")
