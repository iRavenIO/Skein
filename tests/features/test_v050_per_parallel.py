"""`IN PARALLEL {n}` under `PER` (docs/20 · Passes at the same time)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from tests.support.parallel import nap_project, overlap
from tests.support.v021 import journal, write

LOOP = """  RUN [Nap all]
    AS [all]

  SCENARIO OUTLINE: Nap all
    THEN nap {input.seconds} for {x}
      AS [one]
    RETURN {one.value}
    PER [x] IN {input.items}
      IN PARALLEL {4}
"""
EIGHT = list("abcdefgh")


def nap(root: Path, body: str = LOOP, items: Any = EIGHT, seconds: float = 0.2, **options: Any):  # type: ignore[no-untyped-def]
    sk = Skein(root, **options.pop("project", {}))
    return sk.run(write(root, body), {"items": items, "seconds": seconds}, **options)


def test_row_104_four_passes_at_a_time(tmp_path: Path) -> None:
    run = nap(nap_project(tmp_path, "[skein]\nmax_parallel = 8\n"), seconds=0.5)
    assert run.status == "passed", run.explain()
    assert 2 <= overlap(run) <= 4
    assert run.outputs("all")["results"] == EIGHT
    records = journal(run)
    assert {r["branch"] for r in records} == {"root", *(f"2:{n}" for n in range(1, 9))}
    assert json.loads((run.dir / "run.json").read_text())["metrics"]["naps"] == 8


def test_the_console_names_the_branch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = nap_project(tmp_path)
    write(root, LOOP.replace("nap {input.seconds} for {x}", "work {x}"))
    monkeypatch.chdir(root)
    (root / "items.txt").write_text("a\nbad\n")
    assert main(["run", "flows/test.skein", "--input", "items=items.txt"]) == 5
    out = capsys.readouterr().out
    assert "line 6: THEN work {x} [2:1]\n" in out
    assert "one [2:2]: run attempt 1 failed" in out
    assert "line 2: RUN [Nap all]\n" in out


def test_the_limit_of_the_machine_wins(tmp_path: Path) -> None:
    run = nap(nap_project(tmp_path, "[skein]\nmax_parallel = 2\n"))
    assert run.outputs("all")["results"] == EIGHT
    assert overlap(run) == 2


def test_the_limit_of_one_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = nap_project(tmp_path, "[skein]\nmax_parallel = 8\n")
    assert overlap(nap(root, items=EIGHT[:3], max_parallel=1)) == 1
    monkeypatch.chdir(root)
    (root / "items.txt").write_text("a\n")
    write(root, LOOP.replace("{input.seconds}", "0"))
    command = ["run", "flows/test.skein", "--input", "items=items.txt"]
    assert main([*command, "--max-parallel", "1"]) == 0
    assert main([*command, "--max-parallel", "0"]) == 2


def test_the_inline_executor_runs_one_job_at_a_time(tmp_path: Path) -> None:
    run = nap(nap_project(tmp_path), executor="inline", seconds=0)
    assert run.outputs("all")["results"] == EIGHT
    assert overlap(run) == 1


def test_failed_passes_keep_their_place(tmp_path: Path) -> None:
    run = nap(nap_project(tmp_path), items=["a", "bad1", "c", "bad2"], seconds=0)
    assert (run.status, run.exit_status) == ("passed", 5), run.explain()
    outputs = run.outputs("all")
    assert outputs["results"] == ["a", None, "c", None]
    assert outputs["failed"] == 2
    rejected = (run.dir / outputs["rejected"]["$file"]).read_text().splitlines()
    assert [json.loads(line)["pass"] for line in rejected] == [2, 4]


def test_allow_counts_every_pass(tmp_path: Path) -> None:
    body = LOOP + "      ALLOW {1} FAILURES\n"
    run = nap(nap_project(tmp_path), body, items=["bad1", "b", "bad2", "d"], seconds=0)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "too_many_failures"
    assert sum(record["type"] == "call" for record in journal(run)) == 4


def test_stop_on_failure_starts_no_pass_after_the_failure(tmp_path: Path) -> None:
    body = LOOP.replace("{4}", "{2}") + "      STOP ON FAILURE\n"
    run = nap(nap_project(tmp_path), body, items=["a", "bad", *"cdefgh"], seconds=0.1)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.message.startswith("pass 2, item index 1:")
    records = journal(run)
    failed = next(r["seq"] for r in records if r["type"] == "return" and r["failed"])
    assert not [r for r in records if r["type"] == "call" and r["seq"] > failed]
    calls = [r["branch"] for r in records if r["type"] == "call"]
    returned = [r["branch"] for r in records if r["type"] == "return"]
    assert sorted(calls) == sorted(returned)  # the passes that ran were finished


def test_a_stop_lets_the_running_passes_finish_their_line(tmp_path: Path) -> None:
    root = nap_project(tmp_path, "[skein]\nmax_parallel = 4\n")
    path = write(root, LOOP)
    sk = Skein(root)
    run = sk.run(path, {"items": EIGHT, "seconds": 0.3}, stop=Stop.to(6))
    assert run.status == "paused", run.explain()
    records = journal(run)
    commits = [r for r in records if r["type"] == "commit"]
    started = [r for r in records if r["type"] == "attempt.finished"]
    assert 1 <= len(commits) == len(started) <= 4
    first = commits[0]["seq"]
    assert not [r for r in records if r["type"] in ("line.started", "call") and r["seq"] > first]


def test_a_nested_outline_names_both_passes(tmp_path: Path) -> None:
    body = """  RUN [Outer]
    AS [all]

  SCENARIO OUTLINE: Outer
    RUN [Inner]
      AS [inner]
    RUN [Inner]
      AS [again]
    RETURN {inner.results}
    PER [xs] IN {input.items}
      IN PARALLEL {2}

  SCENARIO OUTLINE: Inner
    THEN work {x}
      AS [one]
    RETURN {one.value}
    PER [x] IN {xs}
      IN PARALLEL {2}
"""
    run = nap(nap_project(tmp_path), body, items=[["a", "b"], ["c"]], executor="inline")
    assert run.status == "passed", run.explain()
    assert run.outputs("all")["results"] == [["a", "b"], ["c"]]
    branches = {record["branch"] for record in journal(run)}
    assert {"2:1", "2:2", "2:1/6:1", "2:1/6:2", "2:1/8:1", "2:2/6:1"} <= branches


def test_a_loop_gives_every_round_its_own_branches(tmp_path: Path) -> None:
    body = """  RUN [Nap all]
  THEN the round

  SCENARIO: Again
    RUN [Nap all]
      AS [second]
    GO to [Again] AT MOST 1 TIMES

  SCENARIO OUTLINE: Nap all
    THEN work {x}
    PER [x] IN {input.items}
      IN PARALLEL {2}
""".replace("  THEN the round\n", "  RUN [Again]\n")
    run = nap(nap_project(tmp_path), body, items=["a", "b"], executor="inline")
    assert run.failure is not None and run.failure.reason == "loop_cap"
    calls = [r["branch"] for r in journal(run) if r["type"] == "call" and "item" in r]
    assert calls == ["2:1", "2:2", "6:1", "6:2", "6#2:1", "6#2:2"]


@pytest.mark.parametrize("value", ["{0}", "{-1}", "{x}", "3", "", "{2} passes"])
def test_a_bad_number(tmp_path: Path, value: str) -> None:
    root = nap_project(tmp_path)
    found = Skein(root).check(write(root, LOOP.replace("{4}", value)))
    assert [problem.code for problem in found] == ["S081"]


@pytest.mark.parametrize("value", ["0", '"many"', "true"])
def test_a_bad_limit(tmp_path: Path, value: str) -> None:
    root = nap_project(tmp_path, f"[skein]\nmax_parallel = {value}\n")
    run = nap(root, items=["a"])
    assert run.status == "invalid"
    assert [problem.code for problem in run.problems] == ["C002"]
