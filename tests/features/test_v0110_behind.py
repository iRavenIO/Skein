"""A job that is done again: it does nothing only when the run truly reached its stop (D111).

A killed job is made from a whole one by cutting the journal."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.testing import switches

STEPS = """from pathlib import Path

from skein import Result, when

DONE = Path(__file__).parents[1] / "done.txt"


@when("put {word}", outputs={"w": str})
def put(ctx, word):
    \"\"\"Put a word down.\"\"\"
    with DONE.open("a") as stream:
        stream.write(word + " ")
    return Result(0, outputs={"w": word})


@when("check {word}", outputs={})
def check(ctx, word):
    \"\"\"Fail for a bad word.\"\"\"
    return Result(1 if word == "bad" else 0, message="bad word")
"""
CALL = """FLOW: f
  WHEN put one
    AS [one]
  RUN [Inner]
  WHEN put three
    AS [three]

  SCENARIO: Inner
    WHEN put first
      AS [a]
    WHEN put second
      AS [b]
"""
CLEAN = """FLOW: f
  BACKGROUND:
    ON the run has [failed]
      GO and clean [Clean]

  WHEN put one
    AS [one]
  WHEN check bad
    AS [checked]
  WHEN put three
    AS [three]

  SCENARIO: Clean
    WHEN put rags
      AS [rags]
    WHEN put soap
      AS [soap]
"""
LOOP = """FLOW: f
  WHEN put one
    AS [one]
  RUN [Passes]
  WHEN put three
    AS [three]

  SCENARIO OUTLINE: Passes
    WHEN put {w}
      AS [b]
    PER [w] IN {input.words}
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    files = {"skein.toml": "", "steps/s.py": STEPS, "words.txt": "m\nn\n"}
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    return tmp_path


def part(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, dict[str, Any]]:
    status = main(["part", *arguments])
    out = capsys.readouterr().out
    return status, json.loads(out.rstrip("\n").split("\n")[-1])


def begin(root: Path, capsys: pytest.CaptureFixture[str], flow: str, *more: str) -> str:
    (root / "flows").mkdir(exist_ok=True)
    (root / "flows/f.skein").write_text(flow)
    _, first = part(capsys, "start", "flows/f.skein", "--to", "2" if flow != CLEAN else "6", *more)
    assert first["state"] == "paused", first
    return str(first["run"])


def journal(root: Path, run: str) -> list[str]:
    return (root / ".runs" / run / "journal.jsonl").read_text().splitlines(keepends=True)


def killed(root: Path, run: str, records: list[str]) -> None:
    """The run as a job leaves it that dies after the last of `records`."""
    folder = root / ".runs" / run
    (folder / "journal.jsonl").write_text("".join(records))
    data = json.loads((folder / "run.json").read_text())
    data.update(status="running", exit_status=None)
    data.pop("stopped", None)
    (folder / "run.json").write_text(json.dumps(data))
    if os.environ.get(switches.STORE):  # the store of the suite has the records too
        switches.reset(Skein(root), run)


def lines_started(records: list[str]) -> list[tuple[int, int]]:
    """Where each line started: the number of the record and of the line."""
    found = [(n, json.loads(text)) for n, text in enumerate(records)]
    return [(n, r["line"]) for n, r in found if r["type"] == "line.started"]


@pytest.mark.parametrize("inner", [9, 11])
def test_a_run_line_that_was_killed_inside_is_not_reached(
    inner: int, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = begin(root, capsys, CALL)
    part(capsys, "next", run, "--to", "4")
    records = journal(root, run)
    [at] = [n for n, line in lines_started(records) if line == inner]
    killed(root, run, records[: at + 1])
    status, again = part(capsys, "next", run, "--to", "4")
    assert (status, again["state"], again["stopped"]) == (0, "paused", 4), again
    assert journal(root, run)[-1].count('"run.paused"') == 1
    assert "three" not in (root / "done.txt").read_text()


def test_a_run_line_killed_after_its_call_returned_still_stops(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = begin(root, capsys, CALL)
    part(capsys, "next", run, "--to", "4")
    records = journal(root, run)
    [at] = [n for n, text in enumerate(records) if json.loads(text)["type"] == "return"]
    killed(root, run, records[: at + 1])
    status, again = part(capsys, "next", run, "--to", "4")
    assert (status, again["state"], again["stopped"]) == (0, "paused", 4), again
    assert "three" not in (root / "done.txt").read_text()


def test_a_stop_that_the_run_went_past_without_a_pause(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = begin(root, capsys, CALL)
    part(capsys, "next", run)  # to the end, by a job with no stop
    records = journal(root, run)
    [at] = [n for n, line in lines_started(records) if line == 5]
    killed(root, run, records[: at + 1])
    status, again = part(capsys, "next", run, "--to", "4")
    assert (status, again["state"]) == (0, "paused"), again
    assert journal(root, run) == records[: at + 1]  # nothing was done


def test_a_failed_stop_line_is_cleaned_up_to_the_end(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = begin(root, capsys, CLEAN)
    status, failed = part(capsys, "next", run, "--to", "8")
    assert (status, failed["state"]) == (1, "failed"), failed
    records = journal(root, run)
    [at] = [n for n, line in lines_started(records) if line == 8]
    ends = [n for n, t in enumerate(records) if json.loads(t)["type"] == "attempt.finished"]
    first = next(n for n in ends if n > at)
    for cut in range(first + 1, len(records)):
        killed(root, run, records[:cut])
        status, again = part(capsys, "next", run, "--to", "8")
        assert (status, again["state"], again["exit"]) == (1, "failed", 1), (cut, again)
        assert '"run.finished"' in journal(root, run)[-1], cut


def test_a_stop_inside_a_loop_is_reached_once(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = begin(root, capsys, LOOP, "--input", "words=words.txt")
    status, first = part(capsys, "next", run, "--to", "9")
    assert (status, first["state"], first["stopped"]) == (0, "paused", 9), first
    status, again = part(capsys, "next", run, "--to", "9")
    assert (status, again["state"]) == (0, "paused") and "n" not in (
        root / "done.txt"
    ).read_text().split()


def test_a_run_line_with_passes_killed_in_a_pass_is_not_reached(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = begin(root, capsys, LOOP, "--input", "words=words.txt")
    part(capsys, "next", run, "--to", "4")
    records = journal(root, run)
    for at in [n for n, line in lines_started(records) if line == 9]:
        killed(root, run, records[: at + 1])
        status, again = part(capsys, "next", run, "--to", "4")
        assert (status, again["state"], again["stopped"]) == (0, "paused", 4), again
        assert "three" not in (root / "done.txt").read_text()
