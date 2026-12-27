"""`skein show` with parallel branches (docs/21 · `skein show`), and their span ids."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.storage.branches import branch_notes, read_branches
from tests.support.parallel import nap_project
from tests.support.v021 import journal, write

CONFIG = "[skein]\nmax_parallel = 4\n"
BODY = """  RUN [Side]
    AS [side]
  RUN [Every]
    AS [all]

  SCENARIO: Side
    THEN nap 0.2 for x
      AS [one]
    THEN work two

    IN PARALLEL

  SCENARIO OUTLINE: Every
    THEN nap 0.2 for {x}
      AS [first]
    THEN work {first.value}
    PER [x] IN {input.items}
      IN PARALLEL {2}
"""


@pytest.fixture
def run(tmp_path: Path) -> Any:
    root = nap_project(tmp_path, CONFIG)
    done = Skein(root).run(write(root, BODY), {"items": ["a", "bad", "c"]})
    assert (done.status, done.exit_status) == ("passed", 5), done.explain()
    return done


def test_the_lines_stand_under_their_branch(tmp_path: Path, run: Any) -> None:
    shown = Skein(tmp_path).show(run.id)
    text = shown.text()
    time = r"\d\d:\d\d:\d\d\.\d to \d\d:\d\d:\d\d\.\d"
    took = r"done in \d+\.\d s"
    headings = [line for line in text.splitlines() if line.startswith("branch ")]
    wanted = [
        rf"branch root · {time} · {took} · 9 lines",
        rf"branch 2 · Side \(line 2 of root\) · {time} · {took} · 3 lines",
        rf"branch 4:1 · Every, pass 1 \(line 4 of root\) · {time} · {took} · 2 lines",
    ]
    assert len(headings) == len(wanted), text
    for heading, pattern in zip(headings, wanted, strict=True):
        assert re.fullmatch(pattern, heading), heading
    rows = [(e.branch, e.line, e.result) for e in shown.rows]
    assert rows == [
        ("root", 4, "passed"),
        ("2", 2, "passed"),
        ("2", 8, "passed"),
        ("2", 10, "passed"),
        ("4:1", 15, "passed"),
        ("4:1", 17, "passed"),
    ]
    all_row = next(e for e in shown.rows if e.line == 4)
    assert all_row.outputs is not None and all_row.outputs["failed"] == 1
    assert " · pass 2, item 1 · branch 4:2 · failed" in Skein(tmp_path).show(run.id, "15").text()


def test_json_has_the_same_tree(tmp_path: Path, run: Any) -> None:
    found = json.loads(json.dumps(Skein(tmp_path).show(run.id).json()))
    branches = {b["id"]: b for b in found["branches"]}
    assert [(b["id"], b["caller"], b["pass"], b["status"]) for b in found["branches"]] == [
        ("root", None, None, "done"),
        ("2", "root", None, "done"),
        ("4:1", "root", 1, "done"),
        ("4:2", "root", 2, "failed"),
        ("4:3", "root", 3, "done"),
    ]
    assert {e["branch"] for e in found["executions"]} == {"root", "2", "4:1"}
    assert branches["2"]["started"] < branches["2"]["ended"]
    assert branches["2"]["seconds"] >= 0.2


def test_every_branch_has_a_span(tmp_path: Path, run: Any) -> None:
    spans = {b["id"]: b for b in Skein(tmp_path).show(run.id).json()["branches"]}
    assert len({b["span_id"] for b in spans.values()}) == 5
    assert spans["root"]["parent_span_id"] is None
    assert all(
        b["parent_span_id"] == spans["root"]["span_id"] for i, b in spans.items() if i != "root"
    )
    jobs = [json.loads(p.read_text()) for p in run.dir.rglob("job.json")]
    assert {job["branch"] for job in jobs} == {"2", "4:1", "4:2", "4:3", "root"}
    for job in jobs:
        assert job["parent_span_id"] == spans[job["branch"]]["span_id"]
        assert job["traceparent"].split("-")[2] not in {b["span_id"] for b in spans.values()}


def record(kind: str, second: float, branch: str = "root", **fields: Any) -> dict[str, Any]:
    ts = f"2026-01-01T00:00:{second:06.3f}+00:00"
    return {"type": kind, "ts": ts, "branch": branch, **fields}


def test_the_time_saved_and_the_time_the_run_was_away() -> None:
    """Two passes of 4 s and one of 2 s, two at a time; the run was paused from 4 s to 10 s."""

    def call(second: float, item: int) -> dict[str, Any]:
        name, frame = f"2:{item + 1}", f"root/1.{item + 1}"
        fields = {"frame": frame, "scenario": "S", "item": item, "caller": "root"}
        return record("call", second, name, **fields)

    def back(second: float, item: int) -> dict[str, Any]:
        return record("return", second, f"2:{item + 1}", frame=f"root/1.{item + 1}", failed=False)

    records = [
        record("run.started", 0),
        record("line.started", 0, line=2),
        call(0, 0),
        call(0, 1),
        record("run.paused", 4),
        back(4, 0),
        record("run.resumed", 10),
        call(10, 2),
        back(10, 1),
        back(12, 2),
        record("run.finished", 12, status="passed"),
    ]
    found = read_branches(records)
    assert [b.seconds for b in found.values()] == [6, 4, 4, 2]
    assert branch_notes(records) == [
        "parallel: S (line 2) 3 passes, at most 2 at once, 4.0 s saved"
    ]


def test_a_run_with_one_branch_looks_as_before(tmp_path: Path) -> None:
    root = nap_project(tmp_path, CONFIG)
    done = Skein(root).run(write(root, "  THEN work a\n"))
    assert "\nbranch " not in Skein(root).show(str(done.id)).text()
    assert {r["branch"] for r in journal(done)} == {"root"}
