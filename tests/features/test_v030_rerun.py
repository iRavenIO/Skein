"""Stage 14, T14.4: `skein rerun <run> --from <stop>` (docs/21)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock
from skein.storage.store import open_store
from tests.support.v021 import journal, project, write

THREE = (
    "  THEN work {input.a}\n    AS [one]\n"  # line 2
    "  THEN work {one.value}\n    AS [two]\n"  # line 4
    "  THEN work {two.value}\n    AS [three]\n"  # line 6
)


def skein(root: Path) -> Skein:
    return Skein(root, runs=root / "runs")


def jobs_after_resume(run: Any) -> list[dict[str, Any]]:
    records = journal(run)
    start = next(i for i, r in enumerate(records) if r["type"] == "run.resumed")
    return [r for r in records[start:] if r["type"] == "attempt.started"]


def first_run(tmp_path: Path, body: str = THREE, **inputs: Any) -> tuple[Path, Skein, Any]:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, body), inputs or {"a": "x"}, executor="inline")
    assert run.status == "passed", run.explain()
    return root, sk, run


def snapshot(folder: Path | None) -> dict[str, int]:
    assert folder is not None
    return {str(p.relative_to(folder)): p.stat().st_mtime_ns for p in folder.rglob("*")}


@pytest.mark.own_executor
def test_rerun_from_a_changed_last_line_reuses_the_lines_before_it(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    before = snapshot(old.dir)
    write(root, THREE.replace("THEN work {two.value}", "THEN work again"))
    new = sk.rerun(old.id, "6", executor="inline")
    assert (new.status, new.exit_status) == ("passed", 0), new.explain()
    assert new.id != old.id
    assert len(jobs_after_resume(new)) == 1  # lines 2 and 4 are not executed again
    assert new.outputs("one") == {"value": "x"} and new.outputs("two") == {"value": "x"}
    assert new.outputs("three") == {"value": "again"}
    assert new.dir is not None
    data = json.loads((new.dir / "run.json").read_text())
    assert data["rerun_of"] == {"run": old.id, "from": {"line": 6, "key": "three"}}
    records = journal(new)
    cut = next(i for i, r in enumerate(records) if r["type"] == "run.resumed")
    assert [r["type"] for r in records[:cut]] == [r["type"] for r in journal(old)[:cut]]
    assert (new.dir / "steps").is_dir() and len(list((new.dir / "steps").iterdir())) == 3
    assert snapshot(old.dir) == before  # the old run is not changed


def test_a_changed_line_before_the_cut_is_p035(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    write(root, THREE.replace("THEN work {one.value}", "THEN work {input.a}"))
    new = sk.rerun(old.id, "6", executor="inline")
    assert (new.status, new.exit_status) == ("invalid", 2)
    assert [p.code for p in new.problems] == ["P035"]
    assert new.problems[0].message == f"line 4 changed since run {old.id}; start a new run"


def test_a_line_inserted_above_the_cut_is_p035(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    write(root, "  THEN work {input.a}\n    AS [zero]\n" + THREE)
    new = sk.rerun(old.id, "6", executor="inline")  # line 6 ran in the old run
    assert [p.code for p in new.problems] == ["P035"]


OUTLINE = (
    "  RUN [Each item]\n    AS [passes]\n"  # line 2
    "\n  SCENARIO OUTLINE: Each item\n"
    "    THEN work {item}\n      AS [first]\n"  # line 6
    "    THEN work {first.value}\n      AS [second]\n"  # line 8
    "    RETURN {second.value}\n"
    "\n    PER [item] IN {input.items}\n"
)


def test_a_cut_inside_an_outline_runs_the_outline_again_from_that_line_of_pass_1(
    tmp_path: Path,
) -> None:
    root, sk, old = first_run(tmp_path, OUTLINE, items=["a", "b", "c"])
    write(root, OUTLINE.replace("THEN work {first.value}", "THEN work {first.value}x"))
    new = sk.rerun(old.id, "8", executor="inline")
    assert new.status == "passed", new.explain()
    # Pass 1 reuses line 6 and runs line 8; passes 2 and 3 run both lines.
    assert len(jobs_after_resume(new)) == 5
    assert new.outputs("passes")["results"] == ["ax", "bx", "cx"]


def test_rerun_from_a_line_that_did_not_run(tmp_path: Path) -> None:
    body = (
        "  WHEN the code is 2\n"  # line 2
        "    ON [two]\n      GO to [Other]\n"
        "  THEN work never\n    AS [never]\n"  # line 5
        "\n  SCENARIO: Other\n"
        "    THEN work other\n      AS [elsewhere]\n"
    )
    root = project(tmp_path)
    sk = skein(root)
    old = sk.run(write(root, body), {}, executor="inline")
    assert old.id is not None
    new = sk.rerun(old.id, "5", executor="inline")
    assert new.exit_status == 2
    assert new.problems[0].message == f"line 5 did not run in {old.id}"


def test_a_locked_old_run_cannot_be_rerun(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    lock = RunLock(RunLayout(old.id, open_store(f"file://{root / 'runs'}", old.id)))
    lock.acquire()
    try:
        new = sk.rerun(old.id, "6", executor="inline")
    finally:
        lock.release()
    assert new.exit_status == 2 and new.problems[0].message == f"run {old.id} is locked"


def test_a_running_old_run_cannot_be_rerun(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    data = json.loads((old.dir / "run.json").read_text())
    (old.dir / "run.json").write_text(json.dumps({**data, "status": "running"}))
    new = sk.rerun(old.id, "6", executor="inline")
    assert new.exit_status == 2 and new.problems[0].message == f"run {old.id} is running"


def test_a_run_made_before_0_3_0_cannot_be_rerun(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    plan = json.loads((old.dir / "plan.json").read_text())
    for line in plan["lines"]:
        line.pop("line_hash")
    (old.dir / "plan.json").write_text(json.dumps(plan))
    new = sk.rerun(old.id, "6", executor="inline")
    assert new.exit_status == 2
    assert "made by skein before 0.3.0; start a new run" in new.problems[0].message


def test_rerun_from_and_to(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    new = sk.rerun(old.id, "4", stop=Stop.to(4), executor="inline")
    assert new.stopped == {"line": 4, "key": "two", "by": "to"}, new.explain()
    assert new.id is not None
    done = sk.resume(new.id, executor="inline")
    assert done.status == "passed", done.explain()
    assert done.dir is not None
    data = json.loads((done.dir / "run.json").read_text())
    assert data["rerun_of"]["run"] == old.id  # kept by resume


def test_rerun_last_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--input", "a=x"]) == 0
    old_id = next(p.name for p in (root / ".runs").iterdir())
    write(root, THREE.replace("THEN work {two.value}", "THEN work again"))
    assert main(["rerun", "last", "--from", "three", "--to", "three"]) == 3
    out = capsys.readouterr().out
    new_id = next(p.name for p in (root / ".runs").iterdir() if p.name != old_id)
    assert f"stopped after line 6 [three]; continue: skein resume {new_id}" in out
    assert main(["rerun", "nothing", "--from", "6"]) == 2


def _shift_journal(folder: Path, hours: int) -> None:
    """Move every time of a run's journal back, as if the run were made `hours` ago."""
    from datetime import datetime, timedelta

    path = folder / "journal.jsonl"
    records = [json.loads(line) for line in path.read_text().splitlines()]
    for record in records:
        then = datetime.fromisoformat(record["ts"]) - timedelta(hours=hours)
        record["ts"] = then.isoformat()
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def test_the_duration_of_a_rerun_starts_with_the_rerun(tmp_path: Path) -> None:
    root, sk, old = first_run(tmp_path)
    assert old.dir is not None
    _shift_journal(old.dir, 1)  # the old run was an hour ago
    old_started = journal(old)[0]["ts"]
    old_line_2 = next(r["ts"] for r in journal(old) if r["type"] == "line.started")
    new = sk.rerun(old.id, "6", executor="inline")
    assert new.status == "passed", new.explain()
    shown = sk.show(str(new.id))
    assert shown.json()["seconds"] < 60  # not the hour since the old run began
    assert "· 3600" not in shown.text() and shown.header()[0].endswith(" s")
    data = json.loads((new.dir / "run.json").read_text())  # type: ignore[operator]
    assert data["started"] > old_started
    # The copied lines keep their own times.
    assert shown.rows[0].line == 2 and shown.rows[0].started == old_line_2


def test_a_line_before_the_cut_is_kept_not_resumed(tmp_path: Path) -> None:
    import io

    from skein.storage.logs import Console

    root, sk, old = first_run(tmp_path)
    write(root, THREE.replace("THEN work {two.value}", "THEN work again"))
    stream = io.StringIO()
    new = sk.rerun(old.id, "6", executor="inline", console=Console(stream))
    assert new.status == "passed", new.explain()
    printed = stream.getvalue()
    assert "resumed" not in printed
    assert f"line 4: kept from run {old.id}" in printed
    assert "line 6: THEN work again" in printed
    shown = sk.show(str(new.id))
    assert [row.state for row in shown.rows] == ["kept", "kept", "passed"]
    assert f"line 4 [two] · kept from run {old.id} ·" in sk.show(str(new.id), "4").text()
    executions = shown.json()["executions"]
    assert [e["kept_from"] for e in executions] == [old.id, old.id, None]
    assert [e["status"] for e in executions] == ["passed", "passed", "passed"]


def test_a_plain_resume_still_says_resumed(tmp_path: Path) -> None:
    import io

    from skein.storage.logs import Console

    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline", stop=Stop.to(4))
    stream = io.StringIO()
    done = sk.resume(str(run.id), executor="inline", console=Console(stream))
    assert done.status == "passed"
    assert "line 4: resumed THEN work {one.value}" in stream.getvalue()
    assert "kept from run" not in stream.getvalue()
    assert all(row.state != "kept" for row in sk.show(str(run.id)).rows)
