"""`skein part start | next | end`: a run in parts, one command for each job (D111)."""

from __future__ import annotations

import importlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.testing import switches
from skein.testing.stores import MemoryStore
from tests.features.test_v0110_parts_list import project as listed

STEPS = """from pathlib import Path

from skein import Result, when


@when("put {word}", outputs={"word": str})
def put(ctx, word):
    \"\"\"Put a word down, and keep that it was done.\"\"\"
    with open(Path(__file__).parents[1] / "done.txt", "a") as stream:
        stream.write(word + "\\n")
    return Result(0, outputs={"word": word})


@when("check {word}", outputs={})
def check(ctx, word):
    \"\"\"Fail for the word `bad`.\"\"\"
    return Result(1 if word == "bad" else 0, message="a bad word")
"""
FLOW = """FLOW: f
  WHEN put one
    AS [one]
  WHEN check {input.word}
    AS [checked]
  WHEN put three
    AS [three]
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "project"
    for name, text in {"skein.toml": "", "steps/s.py": STEPS, "flows/f.skein": FLOW}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    monkeypatch.chdir(root)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    return root


def part(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, dict[str, Any], str]:
    status = main(["part", *arguments])
    out, err = capsys.readouterr()
    return status, json.loads(out.rstrip("\n").split("\n")[-1]), out + err


def done(root: Path) -> list[str]:
    return (root / "done.txt").read_text().split()


def test_a_run_in_three_parts(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    run = first["run"]
    assert (status, first) == (0, {"run": run, "state": "paused", "exit": 0, "stopped": 2})
    status, second, _ = part(capsys, "next", run, "--to", "checked")
    assert (status, second["state"], second["stopped"]) == (0, "paused", 4)
    status, last, _ = part(capsys, "next", run)
    assert (status, last) == (0, {"run": run, "state": "passed", "exit": 0, "stopped": None})
    status, over, text = part(capsys, "next", run)
    assert (status, over["state"]) == (0, "passed") and "nothing to do" in text
    status, ended, _ = part(capsys, "end", run)
    assert (status, ended["state"], ended["exit"]) == (0, "passed", 0)
    assert done(project) == ["one", "three"]  # no line ran twice


def test_a_failed_run(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=bad")
    status, second, _ = part(capsys, "next", first["run"])
    assert (status, second["state"], second["exit"]) == (1, "failed", 1)
    status, again, text = part(capsys, "next", first["run"])
    assert (status, again["state"], again["exit"]) == (1, "failed", 1) and "nothing to do" in text
    status, ended, text = part(capsys, "end", first["run"])
    assert (status, ended["state"], ended["exit"]) == (1, "failed", 1)
    assert "a bad word" in text
    assert done(project) == ["one"]


def test_end_of_a_run_that_is_still_paused(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    status, ended, text = part(capsys, "end", first["run"])
    assert (status, ended["state"], ended["exit"]) == (2, "paused", 2)
    assert f"skein part next {first['run']}" in text


def test_a_job_that_is_done_again_does_nothing(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    run = first["run"]
    status, again, text = part(capsys, "next", run, "--to", "one")
    assert (status, again) == (0, {"run": run, "state": "paused", "exit": 0, "stopped": 2})
    assert "nothing to do" in text and done(project) == ["one"]
    part(capsys, "next", run, "--to", "checked")
    status, behind, text = part(capsys, "next", run, "--to", "one")
    assert (status, behind["state"], behind["stopped"]) == (0, "paused", 4)
    assert "nothing to do" in text and done(project) == ["one"]


ROUTED = (
    FLOW.replace(
        "  WHEN check {input.word}\n    AS [checked]\n",
        "  WHEN check {input.word}\n    AS [checked]\n    ON [failed]\n      GO on [Other]\n",
    )
    + "\n  SCENARIO: Other\n    WHEN put other\n      AS [second]\n"
)
CLEANED = (
    FLOW.replace(
        "FLOW: f\n",
        "FLOW: f\n  BACKGROUND:\n    ON the run has [failed]\n      GO and clean [Clean]\n\n",
    )
    + "\n  SCENARIO: Clean\n    WHEN put cleaned\n      AS [cleaned]\n"
)


def test_a_failure_that_ends_the_run_does_not_pause_it(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=bad")
    status, second, _ = part(capsys, "next", first["run"], "--to", "checked")
    assert (status, second["state"], second["exit"]) == (1, "failed", 1)


def test_a_failure_that_has_a_route_pauses(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "flows/f.skein").write_text(ROUTED)
    status, first, _ = part(
        capsys, "start", "flows/f.skein", "--to", "checked", "--input", "word=bad"
    )
    assert (status, first["state"]) == (0, "paused"), first
    status, last, _ = part(capsys, "next", first["run"])
    assert (status, last["state"]) == (0, "passed") and done(project) == ["one", "other"]


def test_the_clean_up_behind_the_stop_runs_in_the_part_that_failed(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "flows/f.skein").write_text(CLEANED)
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=bad")
    status, second, _ = part(capsys, "next", first["run"], "--to", "checked")
    assert (status, second["state"]) == (1, "failed")
    assert done(project) == ["one", "cleaned"]


def test_the_text_fits_the_status(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, _, text = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    assert status == 0 and "Run paused" in text and "exit status" not in text


@pytest.mark.parametrize("how", ["--dotenv", "GITHUB_OUTPUT"])
def test_a_file_that_cannot_be_written_is_said_before_the_run(
    how: str,
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extra = ["--dotenv", "no/x.env"]
    if how == "GITHUB_OUTPUT":
        monkeypatch.setenv(how, str(project / "no/out"))
        extra = []
    status, answer, text = part(
        capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok", *extra
    )
    assert (status, answer["state"], answer["run"]) == (2, "failed", None)
    assert "cannot write" in text and not (project / "done.txt").exists()


def test_a_file_that_fails_after_the_part(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write = Path.write_text

    def full(self: Path, *arguments: Any, **more: Any) -> int:
        if self.name == "p.env":
            raise OSError(28, "No space left on device")
        return write(self, *arguments, **more)

    monkeypatch.setattr(Path, "write_text", full)
    status, answer, text = part(
        capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok", "--dotenv", "p.env"
    )
    assert (status, answer["state"]) == (2, "paused") and answer["run"]
    assert text.count("cannot write") == 1


def test_the_answer_keeps_the_run_that_was_given(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    status, answer, _ = part(capsys, "next", first["run"], "--to", "nothing", "--dotenv", "p.env")
    assert (status, answer["run"]) == (2, first["run"])
    assert f"SKEIN_RUN={first['run']}\n" in (project / "p.env").read_text()
    part(capsys, "start", "flows/none.skein", "--dotenv", "q.env")
    assert "SKEIN_RUN" not in (project / "q.env").read_text()


def test_a_part_that_died_goes_on(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    run = first["run"]
    Skein(".").resume(run)
    journal = project / ".runs" / run / "journal.jsonl"
    lines = journal.read_text().splitlines(keepends=True)
    journal.write_text("".join(lines[:-1]))  # the engine died before its last record
    if os.environ.get(switches.STORE):  # the store of the suite has the record too
        switches.reset(Skein("."), run)
    status, ended, _ = part(capsys, "end", run)
    assert status == 2 and ended["state"] != "passed"
    status, last, _ = part(capsys, "next", run)
    assert (status, last["state"]) == (0, "passed")
    assert done(project) == ["one", "three"]


def test_what_the_platform_reads(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    github = project / "github.txt"
    github.write_text("earlier=1\n")
    monkeypatch.setenv("GITHUB_OUTPUT", str(github))
    _, first, _ = part(
        capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok", "--dotenv", "p.env"
    )
    run = first["run"]
    assert github.read_text() == f"earlier=1\nrun={run}\nstate=paused\nexit=0\n"
    assert (project / "p.env").read_text() == f"SKEIN_RUN={run}\nSKEIN_STATE=paused\nSKEIN_EXIT=0\n"


def test_a_run_that_cannot_begin(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, answer, _ = part(capsys, "start", "flows/f.skein", "--to", "nothing")
    assert (status, answer) == (2, {"run": None, "state": "failed", "exit": 2, "stopped": None})
    status, answer, _ = part(capsys, "next", "none")
    assert (status, answer["state"]) == (2, "failed")
    status, answer, _ = part(capsys, "end", "none")
    assert (status, answer["state"]) == (2, "failed")


def test_problems_are_a_warning(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "flows/g.skein").write_text(
        "FLOW: g\n  RUN [Words]\n\n  SCENARIO OUTLINE: Words\n    WHEN check {word}\n"
        "    PER [word] IN {input.words}\n      ALLOW {1} FAILURES\n"
    )
    (project / "words.txt").write_text("bad\nok\n")
    status, first, _ = part(capsys, "start", "flows/g.skein", "--input", "words=words.txt")
    assert (status, first["state"], first["exit"]) == (0, "problems", 5)
    status, ended, _ = part(capsys, "end", first["run"])
    assert (status, ended["state"], ended["exit"]) == (5, "problems", 5)


def test_another_folder_for_each_part(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    other = project.parent / "other"
    shutil.copytree(project, other)
    shutil.rmtree(project)
    monkeypatch.chdir(other)
    status, last, _ = part(capsys, "next", first["run"])
    assert (status, last["state"]) == (0, "passed")


def test_with_a_remote_store_no_folder_is_carried(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = "memory://parts"
    MemoryStore.roots.pop(url, None)
    (project / "skein.toml").write_text(f'[store]\nurl = "{url}"\n')
    _, first, _ = part(capsys, "start", "flows/f.skein", "--to", "one", "--input", "word=ok")
    other = project.parent / "other"
    shutil.copytree(project, other, ignore=shutil.ignore_patterns(".runs"))
    shutil.rmtree(project)
    monkeypatch.chdir(other)
    status, second, _ = part(capsys, "next", first["run"], "--to", "checked")
    assert (status, second["state"]) == (0, "paused")
    shutil.rmtree(other / ".runs")
    status, last, _ = part(capsys, "next", first["run"])
    assert (status, last["state"]) == (0, "passed")
    shutil.rmtree(other / ".runs")
    status, ended, _ = part(capsys, "end", first["run"])
    assert (status, ended["state"]) == (0, "passed")
    MemoryStore.roots.pop(url, None)


def test_part_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    listed(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["part", "list", "flows/f.skein", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [p["to"] for p in data["parts"]] == ["2", "4", "7", "9"] and data["whole"] == []
    assert data["parts"][2]["secrets"] == ["PRINTER_TOKEN"]
    assert main(["part", "list", "flows/f.skein"]) == 0
    assert "PRINTER_TOKEN" in capsys.readouterr().out


def test_in_a_terminal_the_result_stands_in_words(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("CI", "GITHUB_ACTIONS", "GITLAB_CI"):
        monkeypatch.delenv(name, raising=False)
    module = importlib.import_module("skein.cli.part")  # `skein.cli.part` is its function
    monkeypatch.setattr(module, "is_terminal", lambda stream: True)
    start = ["part", "start", "flows/f.skein", "--to", "one", "--input", "word=ok"]

    assert main(start) == 0
    assert '{"run"' not in capsys.readouterr().out

    status, answer, _ = part(capsys, *start[1:], "--json")
    assert (status, answer["state"]) == (0, "paused")

    monkeypatch.setenv("CI", "true")  # a job has no terminal, whatever it says
    status, answer, _ = part(capsys, *start[1:])
    assert (status, answer["state"]) == (0, "paused")
