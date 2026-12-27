"""The result cache follows the content of input files, not their time (docs/05)."""

import json
import os
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main
from skein.model.controls import Stop
from tests.support.resume import allow_changed_inputs

STEPS = '''from skein import Result, then


@then("size {data:file}", outputs={"size": int}, cache=True)
def size(ctx, data):
    """The size of a file."""
    return Result(0, outputs={"size": len(data.path.read_bytes())})


@then("make {text}", outputs={"n": int})
def make(ctx, text):
    """Nothing."""
    return Result(0, outputs={"n": 1})


@then("see {part:chunk}", outputs={"n": int})
def see(ctx, part):
    """Nothing."""
    return Result(0, outputs={"n": part.stop})
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "steps").mkdir(parents=True)
    (project / "steps/s.py").write_text(STEPS)
    (project / "skein.toml").write_text("")
    (project / "f.skein").write_text("FLOW: F\n  THEN size {input.data}\n    AS [x]\n")
    (tmp_path / "data.txt").write_text("abc")
    return project


def run(root: Path, rehash: bool = False) -> Run:
    found = Skein(root).run(
        "f.skein", inputs={"data": str(root.parent / "data.txt")}, rehash=rehash
    )
    assert found.status == "passed", found.explain()
    return found


def cached(found: Run) -> bool:
    return bool(found.executions[0]["attempts"][0]["result"].get("cached"))


@pytest.mark.own_executor
def test_row_85_a_touch_keeps_the_cache_and_a_changed_byte_does_not(root: Path) -> None:
    data = root.parent / "data.txt"
    assert not cached(run(root))
    os.utime(data, ns=(1, 1))
    assert cached(run(root))
    data.write_text("abd")
    assert not cached(run(root))
    hashes = root / ".runs/.cache/fingerprints.jsonl"
    assert {json.loads(line)["path"] for line in hashes.read_text().splitlines()} == {str(data)}


def test_the_plan_does_not_change_with_the_content(root: Path) -> None:
    plans = []
    for text in ("abc", "abd"):
        (root.parent / "data.txt").write_text(text)
        plans.append(json.loads(((run(root).dir or root) / "plan.json").read_text())["hash"])
    assert plans[0] == plans[1]


@pytest.mark.own_executor
def test_rehash_finds_a_change_that_kept_the_time(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root)
    data = root.parent / "data.txt"
    before = data.stat()
    run(root)
    data.write_text("xyz")
    os.utime(data, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert cached(run(root))
    before_ids = {path.name for path in (root / ".runs").iterdir()}
    assert main(["run", "f.skein", "--input", f"data={data}", "--rehash"]) == 0
    capsys.readouterr()
    (new,) = {path.name for path in (root / ".runs").iterdir()} - before_ids
    assert main(["show", new, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["executions"][0]["status"] == "passed"


def test_cache_clear_forgets_the_hashes(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    run(root)
    assert main(["cache", "clear"]) == 0
    assert not (root / ".runs/.cache/fingerprints.jsonl").exists()


def test_a_run_goes_on_when_its_input_is_gone(root: Path) -> None:
    (root / "f.skein").write_text("FLOW: F\n  THEN size {input.data}\n    AS [x]\n  THEN make it\n")
    allow_changed_inputs(root)
    sk = Skein(root)
    data = root.parent / "data.txt"
    paused = sk.run("f.skein", inputs={"data": str(data)}, stop=Stop.to(2))
    assert paused.status == "paused" and paused.id is not None
    data.unlink()
    found = sk.resume(paused.id)
    assert found.status == "passed", found.explain()
