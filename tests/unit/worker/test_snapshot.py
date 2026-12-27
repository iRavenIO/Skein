"""A worker that gets the project from the run store (docs/16 · Project code)."""

from __future__ import annotations

import hashlib
import json
import tarfile
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.testing.stores import MemoryRoot, MemoryStore

URL = "memory://snapshots"
STEPS = '''import os
from pathlib import Path

from helper import WORD
from skein import Result, then


@then("look around", outputs={"root": str, "names": str, "word": str})
def look(ctx):
    """Where this runs and what is there."""
    root = Path(os.environ["SKEIN_PROJECT_ROOT"])
    names = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    names = [name for name in names if "__pycache__" not in name]
    assert Path.cwd().resolve() == root.resolve()
    return Result(0, outputs={"root": str(root), "names": ",".join(names), "word": WORD})
'''
FLOW = "FLOW: f\n  THEN look around\n"


def toml(project: str, store: str = "sync") -> str:
    return f'[store]\nurl = "{URL}"\n[executors.local]\nstore = "{store}"\nproject = "{project}"\n'


@pytest.fixture
def project(tmp_path: Path) -> Path:
    MemoryStore.roots.pop(URL, None)
    folder = tmp_path / "project"
    for name, text in {
        "skein.toml": toml("snapshot"),
        "steps/s.py": STEPS,
        "helper.py": 'WORD = "from the project"\n',
        "flows/f.skein": FLOW,
        ".gitignore": "secret.txt\n",
        "secret.txt": "x",
        ".env": "TOKEN=x\n",
        "uv.lock": "version = 1\n",
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


@pytest.fixture
def remote(project: Path) -> MemoryRoot:
    return MemoryStore.root(URL)


def options(run: Any, remote: MemoryRoot) -> dict[str, Any]:
    text = remote.get(f"{run.id}/steps/0001-look/attempt-1/job.json")
    found: dict[str, Any] = json.loads(text)["options"]["project"]
    return found


def snapshots(remote: MemoryRoot) -> list[str]:
    return [key for key in remote.puts if key.startswith("snapshots/")]


def test_a_job_runs_in_the_unpacked_project(project: Path, remote: MemoryRoot) -> None:
    run = Skein(project).run("flows/f.skein")
    assert run.status == "passed", run.problems or run.failure
    outputs = run.outputs("look")
    assert outputs["word"] == "from the project"
    assert not Path(outputs["root"]).is_relative_to(project)
    assert outputs["names"] == ".gitignore,flows/f.skein,helper.py,skein.toml,steps/s.py,uv.lock"
    [key] = snapshots(remote)
    digest = hashlib.sha256(b"version = 1\n").hexdigest()
    assert options(run, remote) == {"mode": "snapshot", "snapshot": key, "lock_hash": digest}
    with tarfile.open(fileobj=BytesIO(remote.get(key))) as tar:
        assert "secret.txt" not in tar.getnames() and ".env" not in tar.getnames()

    again = Skein(project).run("flows/f.skein")
    assert again.status == "passed" and snapshots(remote) == [key]
    (project / "helper.py").write_text('WORD = "new"\n')
    assert Skein(project).run("flows/f.skein").outputs("look")["word"] == "new"
    assert len(snapshots(remote)) == 2


def test_no_line_in_a_snapshot_makes_no_archive(project: Path, remote: MemoryRoot) -> None:
    (project / "skein.toml").write_text(toml("image"))
    run = Skein(project).run("flows/f.skein")
    assert run.status == "passed", run.problems or run.failure
    assert snapshots(remote) == [] and run.outputs("look")["root"] == str(project)
    found = options(run, remote)
    assert (found["mode"], found["snapshot"]) == ("image", None)


def test_a_project_that_cannot_be_archived(
    project: Path, remote: MemoryRoot, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "away").symlink_to("/usr")
    run = Skein(project).run("flows/f.skein")
    assert run.exit_status == 4 and run.failure is not None
    assert "cannot be put into the run store: away is a link to /usr" in run.failure.message
    assert json.loads(remote.get(f"{run.id}/run.json"))["status"] == "failed"


@pytest.mark.own_executor
@pytest.mark.parametrize("access", ["sync", "direct"])
def test_an_image_of_another_lock_file_is_refused(
    project: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, access: str
) -> None:
    (project / "skein.toml").write_text(toml("image", access))
    monkeypatch.setattr("skein.executors.local.BASE_VARIABLES", ("PATH", "SKEIN_LOCK_HASH"))
    digest = hashlib.sha256(b"version = 1\n").hexdigest()
    monkeypatch.setenv("SKEIN_LOCK_HASH", digest)
    assert Skein(project).run("flows/f.skein").status == "passed"
    monkeypatch.setenv("SKEIN_LOCK_HASH", "0" * 64)
    run = Skein(project).run("flows/f.skein")
    assert run.failure is not None and "skein image build" in run.failure.message
    assert "000000000000" in run.failure.message and digest[:12] in run.failure.message


def test_a_step_that_changed_is_still_refused(project: Path, remote: MemoryRoot) -> None:
    sk = Skein(project)
    text = (project / "steps/s.py").read_text()
    (project / "steps/s.py").write_text(text.replace('"word": str}', '"word": str, "more": str}'))
    run = sk.run("flows/f.skein")
    assert run.failure is not None and "differs from the planned contract" in run.failure.message
