"""Stage 11, T11.4: a byte source is cloned where free and checked otherwise."""

import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein.storage.store import DirectoryStore
from skein.testing import run_flow
from tests.features.support import feature
from tests.support.resume import allow_changed_inputs, cut, records, resume
from tests.support.rows import large_project

READ = "    THEN read the chunk {x}\n    RETURN {read_the_chunk.sha256}\n"
SCRIBBLE_THEN_READ = (
    "    THEN scribble on data/talk.mp4\n    THEN read the chunk {x}\n"
    "    RETURN {read_the_chunk.sha256}\n"
)


def each_over_talk(root: Path, passes: str) -> Path:
    body = (
        "\n  SCENARIO: Main\n    RUN [Pass]\n      AS [passes]\n"
        f"\n  SCENARIO OUTLINE: Pass\n{passes}\n    PER [x] IN {{input.file}}\n"
        "      IN CHUNKS OF 256 B\n      STOP ON FAILURE\n"
    )
    return feature(root, body)


def hashes(data: bytes) -> list[str]:
    return [hashlib.sha256(data[k : k + 256]).hexdigest() for k in range(0, len(data), 256)]


@pytest.fixture
def clones(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A stand-in for a free clone on this machine: a copy, made by the test only."""
    made: list[str] = []

    def clone(self: DirectoryStore, path: Path, to: str) -> str | None:
        target = self.local_path(to)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        made.append(to)
        return to

    monkeypatch.setattr(DirectoryStore, "clone", clone)
    return made


def first_call(run: Any) -> dict[str, Any]:
    return next(r for r in records(run) if r["type"] == "call" and r.get("item") == 0)


@pytest.mark.own_executor  # a job elsewhere changes only its copy of an input
def test_row_62_after_a_clone_a_change_of_the_original_is_not_read(
    tmp_path: Path, clones: list[str]
) -> None:
    root = large_project(tmp_path)
    allow_changed_inputs(root)
    original = (root / "data/talk.mp4").read_bytes()
    run = run_flow(each_over_talk(root, SCRIBBLE_THEN_READ), {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.dir is not None
    assert (root / "data/talk.mp4").read_bytes() != original  # the passes changed it
    assert run.outputs("passes")["results"] == hashes(original)
    assert clones == ["steps/0001-passes/snapshot/talk.mp4"]
    call = first_call(run)
    assert (call["path"], call["root"], call["snapshot"]) == (clones[0], "run", True)
    assert (run.dir / clones[0]).read_bytes() == original
    job = (run.dir / "steps/0003-read_the_chunk/attempt-1/job.json").read_text()
    assert clones[0] in job  # the snapshot is an input of the job


def test_row_62_without_a_clone_the_chunks_name_the_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DirectoryStore, "clone", lambda self, path, to: None)
    root = large_project(tmp_path)
    run = run_flow(each_over_talk(root, READ), {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.dir is not None
    call = first_call(run)
    assert (call["path"], call["root"], call["snapshot"]) == ("data/talk.mp4", "project", False)
    assert call["size"] == 1024
    assert call["mtime_ns"] == (root / "data/talk.mp4").stat().st_mtime_ns
    assert not (run.dir / "steps/0001-passes/snapshot").exists()


def test_a_real_clone_where_the_file_system_has_one(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    allow_changed_inputs(root)
    original = (root / "data/talk.mp4").read_bytes()
    run = run_flow(each_over_talk(root, SCRIBBLE_THEN_READ), {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    if not first_call(run)["snapshot"]:
        pytest.skip("no copy-on-write file system here")
    assert run.outputs("passes")["results"] == hashes(original)


def test_resume_after_a_crash_reads_the_same_snapshot(tmp_path: Path, clones: list[str]) -> None:
    root = large_project(tmp_path)
    allow_changed_inputs(root)
    original = (root / "data/talk.mp4").read_bytes()
    run = run_flow(each_over_talk(root, READ), {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    # The engine dies in pass 2 of 4, after pass 1 returned.
    keep = next(i for i, r in enumerate(records(run)) if r["type"] == "return") + 1
    cut(run, keep)
    (root / "data/talk.mp4").write_bytes(bytes(1024))  # the original changes meanwhile
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    assert resumed.outputs("passes")["results"] == hashes(original)
    assert clones == ["steps/0001-passes/snapshot/talk.mp4"]  # not cloned again
