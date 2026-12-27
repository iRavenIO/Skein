"""`skein runs summary` (docs/11 · Runs from a script)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from tests.unit.cli.test_run_json import make


def test_the_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make(tmp_path)
    monkeypatch.chdir(tmp_path)
    sk = Skein(tmp_path)
    good, bad = "flows/good.skein", "flows/bad.skein"
    ids = [str(sk.run(feature).id) for feature in (good, bad, good)]
    assert main(["runs", "summary", *ids]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4 and lines[0].split() == [
        *("run", "flow", "status", "exit", "time", "calls", "errors", "tokens", "failed")
    ]
    assert lines[2].split()[:4] == [ids[1], bad, "failed", "1"]
    assert "10 in, 2 out" in lines[1]
    assert main(["runs", "summary", *ids, "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [row["run_id"] for row in rows] == ids
    assert [row["exit_status"] for row in rows] == [0, 1, 0]
    assert rows[0]["calls"] == 1 and rows[1]["calls"] == 0 and rows[0]["failed_passes"] == 0
    assert main(["runs", "summary", "--flow", good, "--json"]) == 0
    assert {row["run_id"] for row in json.loads(capsys.readouterr().out)} == {ids[0], ids[2]}
    assert main(["runs", "summary", "last", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1


def test_wrong_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert main(["runs", "summary"]) == 2
    assert "--flow" in capsys.readouterr().err
    assert main(["runs", "summary", "no-such-run"]) == 2
    assert "no-such-run" in capsys.readouterr().err
    assert main(["runs"]) == 0


def test_a_run_is_named_by_the_end_of_its_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make(tmp_path)
    monkeypatch.chdir(tmp_path)
    run_id = str(Skein(tmp_path).run("flows/good.skein").id)
    assert main(["runs", "summary", run_id.rsplit("-", 1)[1], "--json"]) == 0
    assert [row["run_id"] for row in json.loads(capsys.readouterr().out)] == [run_id]
