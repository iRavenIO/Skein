"""Copying the start of a run for `rerun --from` (T14.4)."""

from __future__ import annotations

import json
from pathlib import Path

from skein.storage.journal import Journal
from skein.storage.prefix import copy_prefix
from skein.storage.store import DirectoryStore


def test_the_records_snapshots_and_step_folders_before_the_cut_are_copied(tmp_path: Path) -> None:
    old = tmp_path / "old"
    for name in ("0001-one/attempt-1", "0002-two/attempt-1", "0003-three/attempt-1"):
        (old / "steps" / name).mkdir(parents=True)
        (old / "steps" / name / "result.json").write_text("{}")
    (old / "context").mkdir()
    (old / "context/root.json").write_text('{"frame": "root"}')
    (old / "context/root.1.json").write_text('{"frame": "root/1"}')
    (old / "driver-state").mkdir()
    (old / "driver-state/x").write_text("kept by the driver")
    records = [
        {"seq": 1, "ts": "t", "type": "run.started", "plan_hash": "h", "inputs": {}},
        {"seq": 2, "ts": "t", "type": "line.started", "frame": "root", "line": 2, "execution": 1},
        {"seq": 3, "ts": "t", "type": "commit", "frame": "root", "version": 2, "reference": "one",
         "outputs": {}, "metrics": {}, "count": True},
    ]  # fmt: skip
    new = tmp_path / "new"
    copy_prefix(DirectoryStore(old), DirectoryStore(new), records, cut=3)
    assert list(Journal(new / "journal.jsonl").read()) == records
    assert sorted(p.name for p in (new / "steps").iterdir()) == ["0001-one", "0002-two"]
    assert (new / "steps/0001-one/attempt-1/result.json").read_text() == "{}"
    assert json.loads((new / "context/root.json").read_text()) == {"frame": "root"}
    assert not (new / "context/root.1.json").exists()  # no record before the cut names it
    assert not (new / "driver-state").exists()


def test_files_are_hard_linked_where_the_store_allows(tmp_path: Path) -> None:
    old = tmp_path / "old"
    (old / "steps/0001-one/files").mkdir(parents=True)
    (old / "steps/0001-one/files/out.txt").write_text("data")
    new = tmp_path / "new"
    copy_prefix(DirectoryStore(old), DirectoryStore(new), [], cut=2)
    copied = new / "steps/0001-one/files/out.txt"
    assert copied.read_text() == "data"
    assert copied.stat().st_ino == (old / "steps/0001-one/files/out.txt").stat().st_ino


def test_job_ids_in_the_copied_journal_name_the_new_run(tmp_path: Path) -> None:
    old, new = tmp_path / "20261212-000000-aaaa", tmp_path / "20261212-000001-bbbb"
    old.mkdir()
    job = {"job_id": f"{old.name}/1/run/1", "run_id": old.name}
    records = [
        {"seq": 1, "ts": "t", "type": "attempt.started", "job_id": job["job_id"], "job": job},
    ]
    copy_prefix(DirectoryStore(old), DirectoryStore(new), records, cut=2)
    (copied,) = Journal(new / "journal.jsonl").read()
    assert copied["job_id"] == f"{new.name}/1/run/1"
    assert copied["job"] == {"job_id": f"{new.name}/1/run/1", "run_id": new.name}


def test_copied_context_snapshots_name_the_new_run(tmp_path: Path) -> None:
    old, new = tmp_path / "20261212-100000-aaaa", tmp_path / "20261212-110000-bbbb"
    (old / "context").mkdir(parents=True)
    snapshot = {
        "run_id": old.name,
        "frame": "root",
        "version": 2,
        "outputs": {"one": {"value": f"{old.name} stays in a value"}},
    }
    (old / "context/root.json").write_text(json.dumps(snapshot))
    records = [{"seq": 1, "ts": "t", "type": "run.started", "plan_hash": "h", "inputs": {}}]
    copy_prefix(DirectoryStore(old), DirectoryStore(new), records, cut=1)
    copied = json.loads((new / "context/root.json").read_text())
    assert copied == {**snapshot, "run_id": new.name}
    assert json.loads((old / "context/root.json").read_text()) == snapshot  # not changed


def test_a_rerun_leaves_no_snapshot_of_the_old_run(tmp_path: Path) -> None:
    from skein import Skein
    from tests.support.v021 import project, write

    root = project(tmp_path)
    sk = Skein(root, runs=root / "runs")
    feature = write(
        root,
        "  RUN [Each item]\n    AS [passes]\n"  # line 2: its passes have frames of their own
        "  THEN work {input.a}\n    AS [after]\n"  # line 4
        "\n  SCENARIO OUTLINE: Each item\n    THEN work {item}\n      AS [echoed]\n"
        "    RETURN {echoed.value}\n\n    PER [item] IN {input.items}\n",
    )
    old = sk.run(feature, {"a": "x", "items": ["p", "q"]}, executor="inline")
    assert old.status == "passed", old.explain()
    new = sk.rerun(str(old.id), "4", executor="inline")
    assert new.status == "passed", new.explain()
    assert new.dir is not None
    snapshots = sorted((new.dir / "context").glob("*.json"))
    assert len(snapshots) > 1
    for path in snapshots:
        assert json.loads(path.read_text())["run_id"] == new.id, path.name
