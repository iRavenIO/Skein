"""`--to`, `--pause` and `rerun --from` with branches (docs/21)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein, cli
from skein.cli import main
from skein.model.controls import Stop
from tests.support.parallel import nap_project
from tests.support.v021 import journal, write

CONFIG = "[skein]\nmax_parallel = 4\n"
OUTLINE = """  RUN [Every]
    AS [all]
  THEN work end

  SCENARIO OUTLINE: Every
    THEN nap {x.seconds} for {x.name}
      AS [first]
    THEN work {first.value}
      AS [second]
    RETURN {second.value}

    PER [x] IN {input.items}
      IN PARALLEL {2}
"""
ITEMS = [
    {"name": "a", "seconds": 0.0},
    {"name": "b", "seconds": 0.6},
    {"name": "c", "seconds": 0.0},
]
SIDE = """  RUN [Side]
    AS [side]
  THEN work main
    AS [main]
  RUN [Join]
    AS [joined]
  RETURN {joined.value}

  SCENARIO: Side
    THEN nap 0.4 for one
      AS [one]
    THEN work two
      AS [two]
    RETURN {two.value}

    IN PARALLEL

  SCENARIO: Join
    THEN work {side.value} joined
      AS [j]
    RETURN {j.value}

    AFTER [Side]
"""


def test_row_107_to_stops_every_branch(tmp_path: Path) -> None:
    root = nap_project(tmp_path, CONFIG)
    sk = Skein(root)
    paused = sk.run(write(root, OUTLINE), {"items": ITEMS}, stop=Stop.to(7))
    assert paused.status == "paused", paused.explain()
    assert paused.id is not None
    records = journal(paused)
    assert records[-1]["type"] == "run.paused"
    assert records[-1]["stop"] == {"line": 7, "key": "every.first", "by": "to", "branch": "2:1"}
    committed = [r["branch"] for r in records if r["type"] == "commit"]
    assert committed == ["2:1", "2:2"]  # the running job of pass 2 finished
    assert [r["line"] for r in records if r["type"] == "line.started"] == [2, 7, 7]
    assert [r["branch"] for r in records if r["type"] == "call"] == ["2:1", "2:2"]
    done = sk.resume(paused.id)
    assert done.status == "passed", done.explain()
    assert done.outputs("all")["results"] == ["a", "b", "c"]
    assert json.loads((done.dir or tmp_path).joinpath("run.json").read_text())["metrics"] == {
        "naps": 3,
        "work": 4,
    }


def test_pause_after_each_line_of_any_branch(tmp_path: Path) -> None:
    root = nap_project(tmp_path, CONFIG)
    sk = Skein(root)
    run = sk.run(write(root, SIDE), stop=Stop.pause())
    stops: list[tuple[int, str]] = []
    while run.status == "paused":
        assert run.id is not None and len(stops) < 9, run.explain()
        stopped = journal(run)[-1]["stop"]
        stops.append((stopped["line"], stopped.get("branch", "root")))
        run = sk.resume(run.id, stop=Stop.pause())
    assert run.status == "passed", run.explain()
    # Line 11 finished while the run was about to pause after line 4: it has its own stop.
    assert stops == [(4, "root"), (11, "2"), (13, "2"), (2, "2"), (20, "root"), (6, "root")]


def test_pause_only_in_the_first_pass(tmp_path: Path) -> None:
    root = nap_project(tmp_path, CONFIG)
    sk = Skein(root)
    run = sk.run(write(root, OUTLINE), {"items": ITEMS}, stop=Stop.pause())
    stops: list[tuple[int, str]] = []
    while run.status == "paused":
        assert run.id is not None and len(stops) < 9, run.explain()
        stopped = journal(run)[-1]["stop"]
        stops.append((stopped["line"], stopped.get("branch", "root")))
        run = sk.resume(run.id, stop=Stop.pause())
    assert stops == [(7, "2:1"), (9, "2:1"), (2, "root"), (4, "root")]


def test_the_prompt_names_the_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = nap_project(tmp_path, CONFIG)
    write(root, SIDE)
    monkeypatch.chdir(root)
    monkeypatch.setattr(cli, "_is_terminal", lambda: True)
    answers = iter(["", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert main(["run", "flows/test.skein", "--pause"]) == 3
    out = capsys.readouterr().out
    assert "line 4 [main] passed in" in out
    assert "line 11 [side.one] in branch 2 passed in" in out
    assert "stopped after line 11 [side.one] in branch 2; continue: skein resume" in out


REFUSED = (
    "rerun --from a line inside a parallel scenario is not supported yet; rerun from the RUN line"
)


@pytest.mark.parametrize(("body", "line"), [(SIDE, 13), (OUTLINE, 9)])
def test_rerun_from_a_line_on_a_branch_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    body: str,
    line: int,
) -> None:
    root = nap_project(tmp_path, CONFIG)
    done = Skein(root).run(write(root, body), {"items": ITEMS})
    assert done.status == "passed", done.explain()
    monkeypatch.chdir(root)
    capsys.readouterr()
    assert main(["rerun", str(done.id), "--from", str(line)]) == 2
    assert REFUSED in capsys.readouterr().err
    again = Skein(root).rerun(str(done.id), "2")  # the RUN line
    assert again.status == "passed", again.explain()


def naps(run: Any) -> list[str]:
    return [r["branch"] for r in journal(run) if r["type"] == "line.started" and r["line"] == 11]


def test_rerun_below_a_scenario_that_still_ran(tmp_path: Path) -> None:
    """Line 4 starts while the job of the parallel scenario runs."""
    root = nap_project(tmp_path, CONFIG)
    sk = Skein(root)
    done = sk.run(write(root, SIDE))
    again = sk.rerun(str(done.id), "4")
    assert again.status == "passed", again.explain()
    assert again.outputs("joined") == {"value": "two joined"}
    assert naps(again) == ["2"]
