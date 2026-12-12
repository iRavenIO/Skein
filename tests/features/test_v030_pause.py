"""Stage 14, T14.3: `skein run --pause` and `skein resume --pause` (docs/21)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from skein import Skein, cli
from skein.cli import main
from skein.model.controls import Stop
from tests.support.v021 import journal, project, write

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


def terminal(monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> Callable[[], list[str]]:
    """A scripted terminal: `isatty` is true and `input` gives `answers` in order."""
    monkeypatch.setattr(cli, "_is_terminal", lambda: True)
    given = iter(answers)
    asked: list[str] = []

    def read(prompt: str) -> str:
        asked.append(prompt)
        try:
            return next(given)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", read)
    return lambda: asked


def only_run(root: Path) -> Path:
    return next(p for p in (root / ".runs").iterdir() if (p / "run.json").is_file())


def status(root: Path) -> str:
    loaded: str = json.loads((only_run(root) / "run.json").read_text())["status"]
    return loaded


def stops(root: Path) -> list[dict[str, Any]]:
    records = [json.loads(x) for x in (only_run(root) / "journal.jsonl").read_text().splitlines()]
    return [r["stop"] for r in records if r["type"] == "run.paused"]


def test_a_scripted_terminal_runs_the_whole_feature_with_three_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    asked = terminal(monkeypatch, ["", "", "c"])
    assert main(["run", str(path), "--input", "a=x", "--pause"]) == 0
    assert len(asked()) == 3
    assert [s["line"] for s in stops(root)] == [2, 4, 6]
    assert all(s["by"] == "pause" for s in stops(root))
    out = capsys.readouterr().out
    assert "line 2 [one] passed in " in out and "· value" in out
    assert status(root) == "passed"


def test_q_leaves_the_run_paused_and_resume_finishes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    terminal(monkeypatch, ["", "q"])
    assert main(["run", str(path), "--input", "a=x", "--pause"]) == 3
    assert status(root) == "paused"
    run_id = only_run(root).name
    assert f"stopped after line 4 [two]; continue: skein resume {run_id}" in capsys.readouterr().out
    assert main(["resume", run_id]) == 0
    assert status(root) == "passed"


def test_s_shows_the_line_and_asks_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    asked = terminal(monkeypatch, ["s", "c"])
    assert main(["run", str(path), "--input", "a=x", "--pause"]) == 0
    assert len(asked()) == 2
    assert '"value": "x"' in capsys.readouterr().out


def test_without_a_terminal_pause_stops_after_one_line_each_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    monkeypatch.setattr(cli, "_is_terminal", lambda: False)
    assert main(["run", str(path), "--input", "a=x", "--pause"]) == 3
    run_id = only_run(root).name
    assert main(["resume", run_id, "--pause"]) == 3
    assert main(["resume", run_id, "--pause"]) == 3
    assert [s["line"] for s in stops(root)] == [2, 4, 6]
    assert main(["resume", run_id, "--pause"]) == 0
    assert status(root) == "passed"
    run = json.loads((only_run(root) / "run.json").read_text())
    assert run["controls"] == {"to": None, "pause": True}


def test_an_outline_of_four_passes_stops_in_pass_one_and_after_the_run_line(
    tmp_path: Path,
) -> None:
    root = project(tmp_path)
    sk = Skein(root, runs=root / "runs")
    path = write(root, OUTLINE)
    run = sk.run(path, {"items": ["a", "bad", "c", "d"]}, executor="inline", stop=Stop.pause())
    seen = [run.stopped]
    while run.stopped is not None:
        assert run.id is not None
        run = sk.resume(run.id, executor="inline", stop=Stop.pause())
        seen.append(run.stopped)
    assert run.status == "passed", run.explain()
    assert seen == [
        {"line": 6, "key": "each_item.echoed", "by": "pause"},
        {"line": 2, "key": "passes", "by": "pause", "passes": 4, "failed": 1},
        None,
    ]
    work = [r for r in journal(run) if r["type"] == "attempt.started"]
    assert len([r for r in work if r["job"]["step"].endswith(":work")]) == 4


def test_pause_and_to_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    # c at the first stop goes on to the --to line; c there goes to the end.
    terminal(monkeypatch, ["c", "c"])
    assert main(["run", str(path), "--input", "a=x", "--pause", "--to", "three"]) == 0
    assert [s["line"] for s in stops(root)] == [2, 6]
    assert json.loads((only_run(root) / "run.json").read_text())["status"] == "passed"


def test_pause_and_to_without_a_terminal_stop_at_the_first_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    monkeypatch.setattr(cli, "_is_terminal", lambda: False)
    assert main(["run", str(path), "--input", "a=x", "--pause", "--to", "three"]) == 3
    assert [s["line"] for s in stops(root)] == [2]
    run = json.loads((only_run(root) / "run.json").read_text())
    assert run["controls"] == {"to": 6, "pause": True}


def test_pause_with_all_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(root / "features"), "--all", "--pause"]) == 2
    assert "--pause" in capsys.readouterr().out
