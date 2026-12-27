"""Stage 14, T14.5: `skein show` (docs/21)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock
from skein.storage.store import open_store
from skein.testing import switches
from tests.features.support import copy_sample
from tests.support.v021 import project, write
from tests.unit.look.support import Terminal, plain

FLAKY = '''from pathlib import Path

from skein import Result, then


@then("try {text}", outputs={"value": str})
def flaky(ctx, text):
    """Fail the first time (a marker file in the project), pass the second; log both."""
    marker = Path(str(text))
    if not marker.exists():
        marker.write_text("seen")
        ctx.log.info("first try fails")
        return Result(1, reason="error", message="not yet")
    ctx.log.info("second try passes")
    return Result(0, outputs={"value": "ok " * 40})
'''

THREE = (
    "  THEN work {input.a}\n    AS [one]\n"  # line 2
    "  THEN work {one.value}\n    AS [two]\n"  # line 4
    "  THEN work {two.value}\n    AS [three]\n"  # line 6
)
OUTLINE = (
    "  RUN [Each item]\n    AS [passes]\n"  # line 2
    "\n  SCENARIO OUTLINE: Each item\n"
    "    THEN work {item}\n      AS [echoed]\n"  # line 6
    "    RETURN {echoed.value}\n"
    "\n    PER [item] IN {input.items}\n"
)


def skein(root: Path) -> Skein:
    return Skein(root, runs=root / "runs")


def test_the_table_of_a_passed_run(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline")
    text = sk.show(str(run.id)).text()
    lines = text.splitlines()
    assert lines[0].startswith(f"run {run.id} · ") and "· passed ·" in lines[0]
    assert lines[1] == "inputs: a"
    assert lines[3].split() == ["#", "line", "key", "step", "status", "tries", "time", "outputs"]
    rows = [line.split() for line in lines[4:]]
    assert [(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows] == [
        ("1", "2", "one", "work", "passed", "1"),
        ("2", "4", "two", "work", "passed", "1"),
        ("3", "6", "three", "work", "passed", "1"),
    ]
    assert lines[4].endswith('value: "x"')


def test_the_table_of_a_failed_run(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "bad"}, executor="inline")
    shown = sk.show(str(run.id))
    assert "failed (exit 1)" in shown.text().splitlines()[0]
    assert [(r.line, r.state) for r in shown.rows] == [(2, "failed")]


def test_the_table_of_a_stopped_run_and_of_a_rerun(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline", stop=Stop.to(4))
    text = sk.show(str(run.id)).text()
    assert "stopped after line 4 [two]" in text.splitlines()[1]
    assert "paused (exit 3)" in text.splitlines()[0]
    done = sk.resume(str(run.id), executor="inline")
    assert done.status == "passed"
    again = sk.rerun(str(run.id), "6", executor="inline")
    header = sk.show(str(again.id)).text().splitlines()[1]
    assert f"rerun of {run.id} from line 6" in header


def test_the_table_of_a_dry_run(tmp_path: Path) -> None:
    root = copy_sample(tmp_path)  # its comment step posts, so a dry run skips it
    sk = skein(root)
    path = root / "flows/dry.skein"
    path.write_text("FLOW: Dry\n  SCENARIO: Main\n    THEN comment hello on 42\n")
    run = sk.run(path, dry_run=True)
    assert run.status == "passed", run.explain()
    assert [r.state for r in sk.show(str(run.id)).rows] == ["skipped"]


@pytest.mark.own_executor
def test_the_table_of_a_run_with_cache_hits(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    path = write(root, "  THEN note the call in {input.target}\n    AS [noted]\n")
    target = str(tmp_path / "calls.txt")
    sk.run(path, {"target": target}, executor="inline", cache=True)
    second = sk.run(path, {"target": target}, executor="inline", cache=True)
    assert [r.state for r in sk.show(str(second.id)).rows] == ["cached"]


def test_the_line_view_of_a_step_with_two_attempts_and_a_step_log(tmp_path: Path) -> None:
    root = project(tmp_path, FLAKY)
    sk = skein(root)
    body = "  THEN try {input.marker}\n    AS [tried]\n    RETRY 2 TIMES EVERY 1 s\n"
    run = sk.run(write(root, body), {"marker": str(tmp_path / "m")}, executor="inline")
    assert run.status == "passed", run.explain()
    shown = sk.show(str(run.id), "tried")
    (execution,) = shown.shown
    assert [a.status for a in execution.attempts] == ["failed", "passed"]
    text = shown.text()
    assert "attempt run 1: failed" in text and "· not yet" in text
    assert "attempt run 2: passed" in text
    assert "first try fails" in text and "second try passes" in text
    assert "step: " in text and "text: {input.marker}" in text
    assert '"value": "ok ok' in text
    row = sk.show(str(run.id)).rows[0]
    assert row.tries == 2
    assert "…" in sk.show(str(run.id)).text().splitlines()[4]  # cut at 60 characters


def test_pass_3_of_an_outline_and_the_run_row(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, OUTLINE), {"items": ["a", "bad", "c", "d"]}, executor="inline")
    table = sk.show(str(run.id))
    assert [(r.line, r.step) for r in table.rows] == [(2, "RUN"), (6, "work")]
    assert "4 passes, 1 failed" in table.text()
    third = sk.show(str(run.id), "6", pass_=3)
    (execution,) = third.shown
    assert execution.passes == (3,) and execution.item == 2
    assert "pass 3, item 2" in third.text()
    assert len(sk.show(str(run.id), "6").shown) == 4


def test_json_round_trips(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline")
    data = json.loads(json.dumps(sk.show(str(run.id)).json()))
    assert data["run"] == run.id and data["status"] == "passed"
    assert [e["line"] for e in data["executions"]] == [2, 4, 6]
    line = json.loads(json.dumps(sk.show(str(run.id), "4").json()))
    assert line["line"] == 4 and line["executions"][0]["outputs"] == {"value": "x"}


def test_show_works_while_the_run_is_locked(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline", stop=Stop.to(2))
    lock = RunLock(RunLayout(str(run.id), open_store(f"file://{root / 'runs'}", str(run.id))))
    lock.acquire()
    try:
        assert [r.line for r in sk.show(str(run.id)).rows] == [2]
    finally:
        lock.release()


def cli(root: Path, monkeypatch: pytest.MonkeyPatch, *argv: str) -> int:
    monkeypatch.chdir(root)
    return main(list(argv))


def test_show_on_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    assert cli(root, monkeypatch, "show") == 2  # an empty run store
    assert "no runs" in capsys.readouterr().err
    assert cli(root, monkeypatch, "run", str(path), "--input", "a=x", "--to", "two") == 3
    capsys.readouterr()
    assert cli(root, monkeypatch, "show") == 0
    assert "stopped after line 4 [two]" in capsys.readouterr().out
    assert cli(root, monkeypatch, "show", "last", "one", "--json") == 0
    data: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert data["line"] == 2
    assert cli(root, monkeypatch, "show", "nothing") == 2
    assert cli(root, monkeypatch, "show", "last", "99") == 2
    assert "P033" in capsys.readouterr().err
    assert cli(root, monkeypatch, "resume", "last") == 0


def test_the_line_view_names_a_project_step_by_its_file(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline")
    shown = sk.show(str(run.id), "4")
    text = shown.text()
    assert "step: steps/steps.py:work\n" in text
    assert "_skein_project_" not in text
    full = shown.json()["executions"][0]["step_id"]
    assert full.startswith("_skein_project_") and full.endswith(":work")


def test_the_line_view_keeps_the_id_of_a_package_step(tmp_path: Path) -> None:
    root = copy_sample(tmp_path)  # its steps come from the package skein_sample
    sk = skein(root)
    path = root / "flows/dry.skein"
    path.write_text("FLOW: Dry\n  SCENARIO: Main\n    THEN comment hello on 42\n")
    run = sk.run(path, dry_run=True)
    assert run.status == "passed", run.explain()
    bound = next(b for b in sk.show(str(run.id)).plan.lines if b.step_id)
    assert not bound.step_id.startswith("_skein_project_")  # type: ignore[union-attr]
    shown = sk.show(str(run.id), "3")
    assert f"step: {bound.step_id}\n" in shown.text()
    assert shown.json()["executions"][0]["step_id"] == bound.step_id


BOOM = '''from skein import then


@then("explode {text}", outputs={"value": str})
def boom(ctx, text):
    """Raise."""
    ctx.log.info("about to fail")
    raise ValueError("no such thing")
'''


def failed_run(tmp_path: Path) -> tuple[Path, Skein, str, Path]:
    root = project(tmp_path, BOOM)
    sk = Skein(root)
    run = sk.run(write(root, "  THEN explode {input.a}\n"), {"a": "x"}, executor="inline")
    assert run.status == "failed"
    [log, *_] = sorted((sk.runs_dir() / str(run.id) / "steps").rglob("step.log"), reverse=True)
    return root, sk, str(run.id), log


def test_a_failed_line_says_where_its_log_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, sk, run_id, log = failed_run(tmp_path)
    shown = sk.show(run_id)
    [execution] = shown.json()["executions"]
    assert execution["log"] == str(log)
    assert f"log file: {log}" in sk.show(run_id, stop="2").text()
    monkeypatch.chdir(root)
    for line in ((), ("2",)):
        assert main(["show", run_id, *line]) == 0
        assert f"log file: {log}" in capsys.readouterr().out  # a program gets the whole path
    with monkeypatch.context() as terminal:
        stream = Terminal()
        terminal.setattr("sys.stdout", stream)
        for name in ("CI", "NO_COLOR", "TERM"):
            terminal.delenv(name, raising=False)
        for line in ((), ("2",)):
            stream.truncate(stream.seek(0))
            assert main(["show", run_id, *line]) == 0
            seen = plain(stream.getvalue())
            assert str(log.relative_to(root)) in seen  # near, and whole so that it can be copied
            assert str(log) not in seen and "log file:" in seen


def test_a_passed_line_has_no_field_for_a_log(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline")
    shown = sk.show(str(run.id))
    assert not any("log" in one for one in shown.json()["executions"])
    assert "log file" not in shown.text()


def test_a_log_that_a_folder_does_not_have_is_not_named(tmp_path: Path) -> None:
    _, sk, run_id, log = failed_run(tmp_path)
    log.unlink()
    [execution] = sk.show(run_id).json()["executions"]
    named = {key: value for key, value in execution.items() if key.startswith("log")}
    if os.environ.get(switches.STORE):  # fetched again from the store of the suite
        assert named == {"log": str(log)} and log.is_file()
        return
    assert not named
    assert "log file" not in sk.show(run_id).text()
