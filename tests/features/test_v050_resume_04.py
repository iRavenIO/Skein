"""Runs made by skein 0.4.0, whose journal names no branches, still resume."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from tests.support.old_runs import copy_project, run_with_status


def test_a_finished_run_of_0_4_0_reports_that_it_is_finished(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = copy_project("0.4.0", tmp_path)
    monkeypatch.chdir(root)
    assert main(["resume", run_with_status(root, "passed")]) == 2
    assert "already finished" in capsys.readouterr().err


def test_a_run_of_0_4_0_paused_inside_a_pass_finishes(tmp_path: Path) -> None:
    root = copy_project("0.4.0", tmp_path)
    paused = run_with_status(root, "paused")
    before = (root / "runs" / paused / "journal.jsonl").read_text()
    assert '"branch"' not in before
    done = Skein(root).resume(paused)
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert done.outputs("asked")["results"] == ["FORTY-TWO"] * 3
    assert done.outputs("again") == {"text": "WHAT?"}
