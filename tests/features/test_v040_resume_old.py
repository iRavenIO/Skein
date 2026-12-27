"""Runs made by skein 0.3.0 still resume (tests/data/run-0.3.0)."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from tests.support.old_runs import copy_project, run_with_status


def test_a_finished_run_of_0_3_0_reports_that_it_is_finished(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = copy_project("0.3.0", tmp_path)
    monkeypatch.chdir(root)
    finished = run_with_status(root, "passed")
    assert main(["resume", finished]) == 2
    assert "already finished" in capsys.readouterr().err


def test_row_103_a_paused_run_of_0_3_0_finishes(tmp_path: Path) -> None:
    root = copy_project("0.3.0", tmp_path)
    paused = run_with_status(root, "paused")
    done = Skein(root).resume(paused)
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert done.outputs("again") == {"text": "FORTY-TWO"}
