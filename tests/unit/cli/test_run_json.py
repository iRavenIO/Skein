"""`skein run --json` (docs/11 · Runs from a script)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein.cli import main
from tests.support import recording

STEPS = '''from skein import File, Result, then


@then("write it", drivers={"asker": ["ask"]}, outputs={"file": File, "count": int})
def write(ctx):
    """Write a file."""
    ctx.drivers.asker.ask("hi")
    path = ctx.workdir / "a.txt"
    path.write_text("a")
    return Result(0, outputs={"file": File(path), "count": 3})


@then("fail it")
def fail(ctx):
    """Fail."""
    return Result.fail("no luck")
'''
GOOD = "FLOW: F\n  THEN write it\n    AS [x]\n  RETURN {x.file} AS [index], {x.count} AS [count]\n"


def make(root: Path) -> None:
    (root / "steps").mkdir()
    (root / "flows").mkdir()
    (root / "steps/s.py").write_text(STEPS)
    (root / "askers.py").write_text(Path(recording.__file__).read_text())
    (root / "skein.toml").write_text('[drivers.asker]\nuse = "askers:LiveAsker"\n')
    (root / "flows/good.skein").write_text(GOOD)
    (root / "flows/bad.skein").write_text("FLOW: F\n  THEN fail it\n")


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    make(tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, Any, str]:
    status = main(["run", *args, "--json"])
    printed = capsys.readouterr()
    return status, json.loads(printed.out), printed.err


def test_a_passed_run(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, data, err = run(capsys, "flows/good.skein")
    assert status == 0
    assert (data["feature"], data["status"], data["exit_status"]) == (
        "flows/good.skein",
        "passed",
        0,
    )
    assert Path(data["folder"]).name == data["run_id"]
    assert data["returns"]["count"] == 3 and Path(data["returns"]["index"]).read_text() == "a"
    assert data["totals"]["calls"] == 1 and data["totals"]["input_tokens"] == 10
    assert data["problems"] == [] and data["failure"] is None
    assert "line 2: THEN write it" in err and "Run passed" in err


def test_a_failed_and_a_refused_run(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, data, _ = run(capsys, "flows/bad.skein")
    assert status == data["exit_status"] == 1
    assert data["failure"]["message"] == "no luck" and data["returns"] == {}
    (root / "flows/bad.skein").write_text("FLOW: F\n  THEN do nothing known\n")
    status, data, err = run(capsys, "flows/bad.skein")
    assert status == data["exit_status"] == 2 and data["run_id"] is None
    assert data["problems"][0]["line"] == 2 and "do nothing known" in err


def test_a_folder(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, data, _ = run(capsys, "flows", "--all")
    assert status == data["exit_status"] == 1
    assert [one["status"] for one in data["runs"]] == ["failed", "passed"]
