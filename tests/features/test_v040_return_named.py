"""`RETURN {a} AS [x] AND {b} AS [y]` (docs/20 · RETURN)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

STEPS = '''from skein import File, Result, given, then


@given("a report on {topic}", outputs={"file": File, "count": int})
def report(ctx, topic):
    """Write a report."""
    if topic == "bad":
        return Result.failed("bad topic")
    path = ctx.workdir / "report.md"
    path.write_text(topic)
    return Result(0, outputs={"file": File(path), "count": len(topic)})


@then("read {file:file} of {count:int}", outputs={"text": str})
def read(ctx, file, count):
    """Read."""
    return Result(0, outputs={"text": f"{file.path.read_text()} {count}"})


@then("take {counts:list} and {results:list}", outputs={"out": str})
def take(ctx, counts, results):
    """Take."""
    return Result(0, outputs={"out": f"{counts} {[r and sorted(r) for r in results]}"})
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    return tmp_path


CALL = """FLOW: F
  SCENARIO: Main
    RUN [Work]
      AS [res]
    THEN read {res.report} of {res.size}
      AS [x]
    RETURN {res.report} AS [report] AND {x.text} AS [text]

  SCENARIO: Work
    GIVEN a report on foxes
      AS [r]
    RETURN {r.file} AS [report] AND {r.count} AS [size]
"""
EACH = """FLOW: F
  SCENARIO: Main
    RUN [Work]
      AS [res]
    THEN take {res.size} and {res.results}
      AS [x]

  SCENARIO OUTLINE: Work
    GIVEN a report on {topic}
      AS [r]
    RETURN {r.file} AS [report] AND {r.count} AS [size]
    PER [topic] IN {input.topics}
"""


def test_row_92_the_caller_reads_every_value(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "f.skein").write_text(CALL)
    monkeypatch.chdir(root)
    assert main(["run", "f.skein"]) == 0
    printed = capsys.readouterr()
    summary = printed.out + printed.err
    assert "returned report: " in summary and "report.md" in summary
    assert 'returned text: "foxes 5"' in summary
    (folder,) = [p.parent for p in (root / ".runs").glob("*/run.json")]
    assert json.loads((folder / "run.json").read_text())["returned"]["text"] == "foxes 5"
    assert main(["show", folder.name]) == 0
    shown = capsys.readouterr().out
    assert 'returned text: "foxes 5"' in shown
    assert "size: 5" in shown  # the RUN line lists each value by its name


def test_an_outline_gives_one_list_per_name(root: Path) -> None:
    (root / "f.skein").write_text(EACH)
    run = Skein(root).run("f.skein", inputs={"topics": ["ox", "bad", "hen"]})
    assert run.status == "passed", run.explain()
    found = run.outputs("res")
    assert found["size"] == [2, None, 3]
    assert [r and Path(r["$file"]).name for r in found["report"]] == [
        "report.md",
        None,
        "report.md",
    ]
    assert found["results"][0]["size"] == 2 and found["results"][1] is None
    assert run.outputs("x")["out"] == "[2, None, 3] [['report', 'size'], None, ['report', 'size']]"


def test_no_pass_gives_empty_lists(root: Path) -> None:
    (root / "f.skein").write_text(EACH)
    run = Skein(root).run("f.skein", inputs={"topics": []})
    assert run.outputs("res")["size"] == [] == run.outputs("res")["report"]


def test_resume_gives_the_same_values(root: Path) -> None:
    for text in (CALL, EACH):
        (root / "f.skein").write_text(text)
        sk = Skein(root)
        full = sk.run("f.skein", inputs={"topics": ["ox", "hen"]})
        assert full.dir is not None and full.id is not None
        journal = full.dir / "journal.jsonl"
        lines = journal.read_text().splitlines(keepends=True)
        last = max(i for i, line in enumerate(lines) if json.loads(line)["type"] == "return")
        journal.write_text("".join(lines[: last + 1]))
        data = json.loads((full.dir / "run.json").read_text())
        (full.dir / "run.json").write_text(json.dumps({**data, "status": "running"}))
        again = sk.resume(full.id)
        assert again.status == "passed", again.explain()
        assert again.outputs("res")["size"] == full.outputs("res")["size"]


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        ("{res.size}", "{res.weight}", "D003"),
        ("{res.size}", "{res.value}", "D003"),
        ("[size]", "[run]", "P011"),
    ],
)
def test_the_planner_knows_the_names(root: Path, old: str, new: str, code: str) -> None:
    (root / "f.skein").write_text(CALL.replace(old, new))
    assert code in [p.code for p in Skein(root).run("f.skein").problems]


def test_a_name_of_the_outline_outputs_is_taken(root: Path) -> None:
    (root / "f.skein").write_text(EACH.replace("[report]", "[failed]"))
    found = Skein(root).run("f.skein", inputs={"topics": []}).problems
    assert [p.code for p in found] == ["P011"]


def test_a_name_of_some_paths_only(root: Path) -> None:
    text = CALL.replace(
        "    GIVEN a report on foxes\n      AS [r]\n",
        "    GIVEN a report on foxes\n      AS [r]\n      ON [count = 9]\n        GO to [Other]\n",
    )
    text += "\n  SCENARIO: Other\n    RETURN {work.r.file} AS [report]\n"
    (root / "f.skein").write_text(text)
    assert [p.code for p in Skein(root).run("f.skein").problems] == ["D002"]
