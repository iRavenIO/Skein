"""Parallel scenarios and `AFTER` (docs/20 · Parallel scenarios)."""

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from tests.support.parallel import nap_project, overlap, spans
from tests.support.v021 import journal, write

REPORT = """  RUN [Index docs]
    AS [docs]
  RUN [Clean data]
    AS [data]
  RUN [Write report]
    AS [report]
  RETURN {report.value}

  SCENARIO: Index docs
    GIVEN nap {input.seconds} for {input.docs}
      AS [index]
    RETURN {index.value}

    IN PARALLEL

  SCENARIO: Clean data
    WHEN nap {input.seconds} for {input.data}
      AS [clean]
    RETURN {clean.value}

    IN PARALLEL

  SCENARIO: Write report
    THEN work {docs.value} and {data.value}
      AS [out]
    RETURN {out.value}

    AFTER [Index docs] AND [Clean data]
""".replace("GIVEN nap", "THEN nap").replace("WHEN nap", "THEN nap")
CONFIG = "[skein]\nmax_parallel = 4\n"
INPUTS = {"docs": "docs", "data": "data", "seconds": 0.5}


def run(tmp_path: Path, body: str = REPORT, config: str = CONFIG, **options: Any) -> Any:
    root = nap_project(tmp_path, config)
    inputs = {**INPUTS, **options.pop("inputs", {})}
    return Skein(root).run(write(root, body), inputs, **options)


def line_started(done: Any, line: int) -> dict[str, Any]:
    return next(r for r in journal(done) if r["type"] == "line.started" and r["line"] == line)


def test_row_105_two_scenarios_at_the_same_time(tmp_path: Path) -> None:
    done = run(tmp_path)
    assert done.status == "passed", done.explain()
    assert done.outputs("report") == {"value": "docs and data"}
    assert done.outputs("docs") == {"value": "docs"}
    assert overlap(done) == 2
    ends = [end for _, end in spans(done).values()][:2]
    started = [start for start, _ in spans(done).values()][-1]
    assert started >= max(ends)  # the report is written after both
    records = journal(done)
    assert {r["branch"] for r in records} == {"root", "2", "4"}
    ended = [r["seq"] for r in records if r["type"] == "branch.finished"]
    assert line_started(done, 6)["seq"] > max(ended)
    assert json.loads((done.dir / "run.json").read_text())["metrics"] == {"naps": 2, "work": 1}


def test_the_summary_lists_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = nap_project(tmp_path, CONFIG)
    (root / "items.txt").write_text("a\nb\nc\nd\n")
    write(root, EVERY.replace("work {x}", "nap 0.3 for {x}"))
    monkeypatch.chdir(root)
    assert main(["run", "flows/test.skein", "--input", "items=items.txt"]) == 0
    summary = capsys.readouterr().out.split("Run passed", 1)[1]
    assert re.search(r"  parallel: Every \(line 2\) done in \d+\.\d s\n", summary)
    assert re.search(
        r"  parallel: Every \(line 2\) 4 passes, at most 2 at once, \d+\.\d s saved\n", summary
    )


def test_one_at_a_time_gives_the_same(tmp_path: Path) -> None:
    done = run(tmp_path, config="", max_parallel=1, inputs={"seconds": 0})
    assert done.status == "passed", done.explain()
    assert done.outputs("report") == {"value": "docs and data"}
    assert overlap(done) == 1


def test_a_failed_scenario_fails_the_line_that_waits(tmp_path: Path) -> None:
    done = run(tmp_path, inputs={"data": "bad", "seconds": 0})
    assert done.status == "failed"
    assert done.failure is not None and done.failure.reason == "after_failed"
    assert done.failure.message == (
        "the parallel scenario 'Clean data' (line 4) failed: failed: bad text bad"
    )
    assert line_started(done, 6)


def test_the_route_of_the_waiting_line_handles_it(tmp_path: Path) -> None:
    body = REPORT.replace(
        "    AS [report]\n  RETURN {report.value}\n",
        "    ON a missing part [failed]\n      GO to [Say so]\n",
    )
    body += "\n  SCENARIO: Say so\n    RETURN {run.failure.reason}\n"
    done = run(tmp_path, body, inputs={"data": "bad", "seconds": 0})
    assert done.status == "passed", done.explain()
    assert {r["status"] for r in journal(done) if r["type"] == "branch.finished"} == {
        "done",
        "failed",
    }


ALONE = """  RUN [Side]
  THEN work main

  SCENARIO: Side
    THEN nap {input.seconds} for {input.data}

    IN PARALLEL
"""


def test_the_run_waits_for_a_scenario_nobody_names(tmp_path: Path) -> None:
    done = run(tmp_path, ALONE)
    assert done.status == "passed", done.explain()
    assert [r["type"] for r in journal(done)][-2:] == ["branch.finished", "run.finished"]


def test_a_failure_nobody_sees_fails_the_run(tmp_path: Path) -> None:
    done = run(tmp_path, ALONE, inputs={"data": "bad", "seconds": 0})
    assert done.status == "failed"
    assert done.failure is not None and done.failure.message == "bad text bad"
    assert done.outputs("work") == {"value": "main"}  # the lines below went on


def test_a_failed_run_waits_for_what_it_started(tmp_path: Path) -> None:
    body = ALONE.replace("work main", "work bad")
    body = "  BACKGROUND:\n    ON a problem [failed]\n      GO to [Tidy up]\n\n" + body
    body += "\n  SCENARIO: Tidy up\n    THEN work tidy\n      AS [tidied]\n"
    done = run(tmp_path, body, inputs={"seconds": 0.5})
    assert done.status == "failed"
    records = journal(done)
    handler = next(r["seq"] for r in records if r["type"] == "jump" and r.get("handler"))
    assert next(r["seq"] for r in records if r["type"] == "branch.finished") < handler
    assert done.outputs("tidy_up.tidied") == {"value": "tidy"}


INSIDE = """  RUN [Each item]
    AS [all]

  SCENARIO OUTLINE: Each item
    RUN [Left]
      AS [left]
    RUN [Right]
      AS [right]
    RUN [Both]
      AS [both]
    RETURN {both.value}
    PER [x] IN {input.items}
      IN PARALLEL {2}

  SCENARIO: Left
    THEN work left {x}
      AS [l]
    RETURN {l.value}

    IN PARALLEL

  SCENARIO: Right
    THEN work right {x}
      AS [r]
    RETURN {r.value}

    IN PARALLEL

  SCENARIO: Both
    THEN work {each_item.left.value} {each_item.right.value}
      AS [b]
    RETURN {b.value}

    AFTER [left] AND [right]
"""
WANTED = ["left a right a", "left b right b", "left c right c"]

CHAIN = """  RUN [First]
    AS [first]
  RUN [Second]
    AS [second]
  RUN [Third]
    AS [third]
  RETURN {third.value}

  SCENARIO: First
    THEN work 1
      AS [one]
    RETURN {one.value}

    IN PARALLEL

  SCENARIO: Second
    THEN work {first.value}2
      AS [two]
    RETURN {two.value}

    IN PARALLEL
    AFTER [First]

  SCENARIO: Third
    THEN work {second.value}3
      AS [three]
    RETURN {three.value}

    AFTER [Second]
"""

EVERY = """  RUN [Every]
    AS [all]
  RUN [Count]
    AS [counted]
  RETURN {counted.value}

  SCENARIO OUTLINE: Every
    THEN work {x}
      AS [one]
    RETURN {one.value}

    PER [x] IN {input.items}
      IN PARALLEL {2}
    IN PARALLEL

  SCENARIO: Count
    THEN work {all.failed} failed
      AS [n]
    RETURN {n.value}

    AFTER [Every]
"""

LOOP = """  GO to [Round]

  SCENARIO: Round
    RUN [Side]
      AS [side]
    RUN [Look]
      AS [look]
      ON enough [failed]
        GO to [Close]
    GO to [Round] AT MOST 2 TIMES

  SCENARIO: Side
    THEN work side
      AS [s]
    RETURN {s.value}

    IN PARALLEL

  SCENARIO: Look
    THEN work {round.side.value}

    AFTER [Side]

  SCENARIO: Close
    THEN work close
"""


def test_inside_every_pass(tmp_path: Path) -> None:
    done = run(tmp_path, INSIDE, inputs={"items": ["a", "b", "c"]})
    assert done.status == "passed", done.explain()
    assert done.outputs("all")["results"] == WANTED
    assert "2:1/6" in {r["branch"] for r in journal(done)}
    assert json.loads((done.dir / "run.json").read_text())["metrics"]["work"] == 9


def test_a_parallel_scenario_that_waits_for_another(tmp_path: Path) -> None:
    done = run(tmp_path, CHAIN)
    assert done.status == "passed", done.explain()
    assert done.outputs("third") == {"value": "123"}


def test_an_outline_as_a_parallel_scenario(tmp_path: Path) -> None:
    done = run(tmp_path, EVERY, inputs={"items": ["a", "bad", "c"]})
    assert (done.status, done.exit_status) == ("passed", 5), done.explain()
    assert done.outputs("counted") == {"value": "1 failed"}
    assert done.outputs("all")["results"] == ["a", None, "c"]
    assert "2/2:1" in {r["branch"] for r in journal(done)}


def test_a_loop_starts_it_again(tmp_path: Path) -> None:
    done = run(tmp_path, LOOP)
    assert done.failure is not None and done.failure.reason == "loop_cap", done.explain()
    started = [r["branch"] for r in journal(done) if r["type"] == "branch.started"]
    assert started == ["5", "5#2", "5#3"]


@pytest.mark.parametrize("other", ["{input.seconds}", "0.05"], ids=["together", "other first"])
def test_a_stop_inside_a_parallel_scenario(tmp_path: Path, other: str) -> None:
    root = nap_project(tmp_path, CONFIG)
    sk = Skein(root)
    body = REPORT.replace("{input.seconds} for {input.data}", f"{other} for {{input.data}}")
    paused = sk.run(write(root, body), INPUTS, stop=Stop.to(11))
    assert paused.status == "paused", paused.explain()
    assert paused.id is not None
    records = journal(paused)
    assert records[-1]["stop"]["branch"] == "2"
    # The other branch may commit first and go on; nothing starts once the line has run.
    stop = next(r["seq"] for r in records if r["type"] == "commit" and r["branch"] == "2")
    assert not [r for r in records if r["type"] == "line.started" and r["seq"] > stop]
    done = sk.resume(paused.id)
    assert done.status == "passed", done.explain()
    assert done.outputs("report") == {"value": "docs and data"}
    jobs = [r["job_id"] for r in journal(done) if r["type"] == "attempt.finished"]
    assert len(jobs) == len(set(jobs)) == 3


@pytest.mark.parametrize(
    ("body", "inputs", "key", "wanted"),
    [
        (REPORT, {}, "report", {"value": "docs and data"}),
        (INSIDE, {"items": ["a", "b"]}, "all", WANTED[:2]),
        (CHAIN, {}, "third", {"value": "123"}),
        (EVERY, {"items": ["a", "bad", "c"]}, "counted", {"value": "1 failed"}),
        (LOOP, {}, None, None),
        (REPORT, {"data": "bad"}, None, None),
        (ALONE, {"data": "bad"}, None, None),
    ],
    ids=["report", "inside", "chain", "outline", "loop", "after_failed", "alone"],
)
def test_a_resume_at_every_point(
    tmp_path: Path, body: str, inputs: dict[str, Any], key: str | None, wanted: Any
) -> None:
    """Cut the journal after each record, as a crash would, and resume."""
    root = nap_project(tmp_path, CONFIG)
    sk = Skein(root)
    whole = sk.run(write(root, body), {**INPUTS, "seconds": 0, **inputs}, executor="inline")
    assert whole.id is not None and whole.dir is not None, whole.explain()
    first = json.loads((whole.dir / "run.json").read_text())
    file = whole.dir / "journal.jsonl"
    lines = file.read_text().splitlines(keepends=True)
    for cut in range(1, len(lines)):
        file.write_text("".join(lines[:cut]))
        known = {json.loads(line).get("job_id", "0/0").split("/")[1] for line in lines[:cut]}
        for folder in (whole.dir / "steps").iterdir():
            if str(int(folder.name.split("-")[0])) not in known:
                shutil.rmtree(folder)
        done = sk.resume(whole.id, executor="inline")
        again = json.loads((whole.dir / "run.json").read_text())
        at = cut, lines[cut - 1], done.explain()
        for field in ("status", "exit_status", "metrics", "failure", "returned"):
            assert again.get(field) == first.get(field), (field, *at)
        if key is not None:
            outputs = done.outputs(key)
            assert outputs.get("results", outputs) == wanted, at
