"""What an earlier run returned, as an input (docs/09 · Results of an earlier run)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main
from skein.model.controls import Stop

STEPS = '''from skein import File, Result, then


@then("make {text}", outputs={"index": File, "count": int, "notes": list[File]})
def make(ctx, text):
    """Write a file."""
    if text == "broken":
        return Result.fail("broken")
    path = ctx.workdir / "index.txt"
    path.write_text(text)
    return Result(0, outputs={"index": File(path), "count": len(text), "notes": [File(path)]})


@then("read {index:file} and {count:int}", outputs={"text": str}, cache=True)
def read(ctx, index, count):
    """Read."""
    return Result(0, outputs={"text": f"{index.read_text()} {count}"})


@then("list {notes:files}", outputs={"text": str})
def listed(ctx, notes):
    """List."""
    return Result(0, outputs={"text": " ".join(note.read_text() for note in notes)})


@then("wait a bit")
def wait(ctx):
    """Nothing."""
'''
A = (
    "FLOW: A\n  THEN make {input.text}\n    AS [m]\n"
    "  RETURN {m.index} AS [index], {m.count} AS [count], {m.notes} AS [notes]\n"
)
B = (
    "FLOW: B\n  THEN wait a bit\n"
    "  THEN read {input.index} and {input.count}\n    AS [r]\n  RETURN {r.text}\n"
)
INPUTS = {"index": "run://last/a/index", "count": "run://last/a/count"}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "flows/a.skein").write_text(A)
    (tmp_path / "flows/b.skein").write_text(B)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def make(root: Path, text: str) -> str:
    return str(Skein(root).run("flows/a.skein", inputs={"text": text}).id)


def read(root: Path, **inputs: Any) -> Run:
    return Skein(root).run("flows/b.skein", inputs={**INPUTS, **inputs})


def cached(run: Run) -> bool:
    return bool(run.executions[1]["attempts"][-1]["result"].get("cached"))


def message(root: Path, uri: str) -> str:
    problems = Skein(root).plan("flows/b.skein", {"index": uri, "count": 1}).problems
    assert [p.code for p in problems] == ["P037"], problems
    return problems[0].message


def test_row_100_a_file_and_a_value(root: Path) -> None:
    made = make(root, "hello")
    run = read(root)
    assert run.status == "passed", run.explain()
    assert run.outputs("r") == {"text": "hello 5"} and run.dir is not None
    data = json.loads((run.dir / "run.json").read_text())
    assert data["inputs_resolved"] == {
        "index": f"run://{made}/a/index",
        "count": f"run://{made}/a/count",
    }
    named = read(root, index=f"run://{made}/a/index", count=f"run://{made}/a.skein/count")
    assert named.outputs("r") == {"text": "hello 5"}


@pytest.mark.own_executor
def test_the_cache_follows_the_content(root: Path) -> None:
    make(root, "hello")
    assert not cached(read(root))
    make(root, "hello")
    assert cached(read(root))
    make(root, "jelly")
    changed = read(root)
    assert not cached(changed) and changed.outputs("r") == {"text": "jelly 5"}


def test_last_skips_failed_and_dry_runs(root: Path) -> None:
    make(root, "good")
    assert Skein(root).run("flows/a.skein", inputs={"text": "broken"}).status == "failed"
    Skein(root).run("flows/a.skein", inputs={"text": "dry"}, dry_run=True)
    assert read(root).outputs("r") == {"text": "good 4"}


def test_resume_reads_the_same_run(root: Path) -> None:
    make(root, "first")
    sk = Skein(root)
    paused = sk.run("flows/b.skein", inputs=INPUTS, stop=Stop.to(2))
    assert paused.status == "paused" and paused.id is not None
    make(root, "second run")
    done = Skein(root).resume(paused.id)
    assert done.status == "passed" and done.outputs("r") == {"text": "first 5"}
    assert done.dir is not None
    assert "inputs_resolved" in json.loads((done.dir / "run.json").read_text())


def test_a_list_of_files(root: Path) -> None:
    make(root, "one")
    (root / "flows/c.skein").write_text("FLOW: C\n  THEN list {input.notes}\n    AS [r]\n")
    run = Skein(root).run("flows/c.skein", inputs={"notes": "run://last/a/notes"})
    assert run.status == "passed", run.explain()
    assert run.outputs("r") == {"text": "one"}


def test_an_unnamed_value(root: Path) -> None:
    make(root, "hello")
    read(root)
    (root / "flows/c.skein").write_text("FLOW: C\n  THEN make {input.text}\n    AS [m]\n")
    run = Skein(root).run("flows/c.skein", inputs={"text": "run://last/b/result"})
    assert run.status == "passed", run.explain()
    assert run.outputs("m")["count"] == len("hello 5")


def test_problems(root: Path) -> None:
    make(root, "ok")
    failed = Skein(root).run("flows/a.skein", inputs={"text": "broken"})
    assert "it returned index, count, notes" in message(root, "run://last/a/indx")
    assert "no passed run of b.skein" in message(root, "run://last/b/index")
    assert "no flow 'zz'" in message(root, "run://last/zz/index")
    assert "no run 'nope'" in message(root, "run://nope/a/index")
    assert "has not passed" in message(root, f"run://{failed.id}/a/index")
    assert "is a run of a.skein, not of b" in message(root, f"run://{failed.id}/b/index")
    assert "does not name" in message(root, "run://last/index")
    (root / "flows/more").mkdir()
    (root / "flows/more/a.skein").write_text(A)
    ambiguous = message(root, "run://last/a/index")
    assert "a.skein, more/a.skein" in ambiguous
    assert "no passed run of more/a.skein" in message(root, "run://last/more/a/index")
    planned = Skein(root).plan(
        "flows/b.skein",
        {name: uri.replace("/a/", "/a.skein/") for name, uri in INPUTS.items()},
    )
    assert planned.problems == ()


def test_only_an_input_can_name_a_run(root: Path) -> None:
    (root / "flows/b.skein").write_text("FLOW: B\n  THEN read run://last/a/index and 1\n")
    (problem,) = Skein(root).plan("flows/b.skein").problems
    assert problem.code == "P037" and "only as the value of a run input" in problem.message


def test_the_command_line(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make(root, "cli")
    args = [f"--input={name}={uri}" for name, uri in INPUTS.items()]
    assert main(["run", "flows/b.skein", *args]) == 0
    assert "cli 3" in capsys.readouterr().out


ROW_STEPS = '''from dataclasses import fields

from skein import Result, Rows, then
from skein.rows import index


@then("index {path:file}", outputs={"rows": Rows})
def indexed(ctx, path):
    """Index."""
    found = index(path.path, ctx.workdir)
    rows = Rows.from_json({"$type": "Rows", **found})
    return Result(0, outputs={"rows": rows})


@then("say {row}", outputs={"text": str})
def say(ctx, row):
    """Say."""
    return Result(0, outputs={"text": row["name"]})
'''


def test_rows(root: Path) -> None:
    (root / "steps/rows.py").write_text(ROW_STEPS)
    (root / "people.csv").write_text("name\nAda\nBob\n")
    (root / "flows/c.skein").write_text(
        "FLOW: C\n  THEN index people.csv\n    AS [i]\n  RETURN {i.rows} AS [people]\n"
    )
    (root / "flows/d.skein").write_text(
        "FLOW: D\n  SCENARIO: Main\n    RUN [Each person]\n      AS [all]\n\n"
        "  SCENARIO OUTLINE: Each person\n    THEN say {person}\n      AS [s]\n"
        "    RETURN {s.text}\n    PER [person] IN {input.people}\n"
    )
    first = Skein(root).run("flows/c.skein")
    assert first.status == "passed", first.explain()
    run = Skein(root).run("flows/d.skein", inputs={"people": "run://last/c/people"})
    assert run.status == "passed", run.explain()
    assert "Ada" in str(run.outputs("all")) and "Bob" in str(run.outputs("all"))
