"""Resume after the engine process is killed, through the CLI and real worker processes."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from tests.features.support import copy_sample, local_steps

pytestmark = pytest.mark.smoke

SKEIN = str(Path(sys.executable).parent / "skein")

STEPS = '''import time

from skein import Result, then


@then("rest for {seconds:int} seconds", outputs={"rested": int})
def rest(ctx, seconds):
    """Sleep, then report how long."""
    time.sleep(seconds)
    return Result(0, outputs={"rested": seconds})


@then("comment slowly {text} on {mr:int}", drivers={"gitlab": ["post_note"]})
def comment_slowly(ctx, text, mr):
    """Post a note, then sleep."""
    ctx.drivers.gitlab.post_note(mr, text)
    time.sleep(30)
    return Result(0)
'''

FEATURE = """FEATURE: Resume
  BACKGROUND:
    ON [failed]
      GO to [Report the failure]

  SCENARIO: Main
    THEN collect the changed files of 42
    {second}

  SCENARIO: Report the failure
    THEN notify the channel {{config.team.channel}} about {{run.failure.step}}
"""


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    root = copy_sample(tmp_path)
    local_steps(root, STEPS)
    return root


def write(sample: Path, second: str) -> str:
    (sample / "features/resume.feature").write_text(FEATURE.format(second=second))
    return "features/resume.feature"


def skein(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [SKEIN, *args], cwd=cwd, capture_output=True, text=True, timeout=120, check=False
    )


def records(folder: Path) -> list[dict[str, Any]]:
    path = folder / "journal.jsonl"
    if not path.exists():
        return []
    lines = path.read_text().split("\n")[:-1]
    return [json.loads(line) for line in lines]


def run_folder(sample: Path) -> Path:
    (folder,) = [p for p in (sample / ".runs").iterdir() if not p.name.startswith(".")]
    return folder


def _kill_group(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


def kill_during_second_step(sample: Path, feature: str, ready: Any) -> tuple[Path, int]:
    """Start `skein run`, wait until the second step's worker is running and `ready` holds,
    then kill the engine and the worker, as a machine crash would."""
    engine = subprocess.Popen(
        [SKEIN, "run", feature],
        cwd=sample,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    worker = None
    deadline = time.monotonic() + 60
    try:
        while time.monotonic() < deadline:
            folders = list((sample / ".runs").glob("2*")) if (sample / ".runs").exists() else []
            if folders:
                found = [
                    r
                    for r in records(folders[0])
                    if r["type"] == "attempt.started"
                    and r.get("locator")
                    and r["job_id"].split("/")[1] == "2"
                ]
                if found and ready(folders[0]):
                    worker = int(found[-1]["locator"])
                    break
            assert engine.poll() is None, "the engine ended before the second step started"
            time.sleep(0.05)
        assert worker is not None, "the second step never started"
    finally:
        os.killpg(engine.pid, signal.SIGKILL)
        engine.wait(10)
    _kill_group(worker)
    return run_folder(sample), worker


def calls(folder: Path, driver: str, name: str) -> int:
    path = folder / f"driver-state/{driver}/calls.jsonl"
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text().splitlines() if json.loads(line)[0] == name)


def test_row_27_a_safe_step_runs_again(sample: Path) -> None:
    feature = write(sample, "THEN rest for 3 seconds")
    folder, _ = kill_during_second_step(sample, feature, lambda folder: True)
    assert not any(r["type"] == "run.finished" for r in records(folder))
    done = skein("resume", folder.name, cwd=sample)
    assert done.returncode == 0, done.stdout + done.stderr
    data = json.loads((folder / "run.json").read_text())
    assert data["status"] == "passed"
    assert (folder / "steps/0002-rest/attempt-1-r1/result.json").exists()
    types = [r["type"] for r in records(folder)]
    assert types.count("run.resumed") == 1 and types[-1] == "run.finished"


def test_row_28_a_step_that_is_not_safe_is_interrupted(sample: Path) -> None:
    feature = write(sample, "THEN comment slowly hello on 42")
    folder, _ = kill_during_second_step(
        sample, feature, lambda folder: calls(folder, "gitlab", "post_note") == 1
    )
    done = skein("resume", folder.name, cwd=sample)
    assert done.returncode == 1, done.stdout + done.stderr
    data = json.loads((folder / "run.json").read_text())
    assert data["status"] == "failed"
    assert data["failure"]["reason"] == "interrupted"
    assert calls(folder, "gitlab", "post_note") == 1
    assert calls(folder, "chat", "post") == 1
    assert "Report the failure" in data["path"]


def cut_before_last_comment_result(sample: Path) -> Path:
    feature = write(sample, "THEN comment hello on 42")
    first = skein("run", feature, cwd=sample)
    assert first.returncode == 0, first.stdout + first.stderr
    folder = run_folder(sample)
    every = records(folder)
    last = max(
        i
        for i, r in enumerate(every)
        if r["type"] == "attempt.finished" and r["job_id"].endswith("/2/run/1")
    )
    (folder / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in every[:last]))
    return folder


def test_row_55_resume_finds_a_finished_job(sample: Path) -> None:
    folder = cut_before_last_comment_result(sample)
    assert calls(folder, "gitlab", "post_note") == 1
    done = skein("resume", folder.name, cwd=sample)
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads((folder / "run.json").read_text())["status"] == "passed"
    assert calls(folder, "gitlab", "post_note") == 1
    assert not list(folder.glob("steps/0002-comment/attempt-1-r*"))


HOLDER = """
import sys
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock
from skein.storage.store import open_store

root, run_id = sys.argv[1], sys.argv[2]
RunLock(RunLayout(run_id, open_store(f"file://{root}", run_id))).acquire()
print("held", flush=True)
sys.stdin.readline()
"""


def test_row_56_two_engines(sample: Path) -> None:
    folder = cut_before_last_comment_result(sample)
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(sample / ".runs"), folder.name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdin is not None
        assert holder.stdout.readline().strip() == "held"
        done = skein("resume", folder.name, cwd=sample)
        assert done.returncode == 2, done.stdout + done.stderr
        assert "locked" in done.stdout
        assert calls(folder, "gitlab", "post_note") == 1
        assert not any(r["type"] == "run.resumed" for r in records(folder))
    finally:
        if holder.stdin is not None:
            holder.stdin.write("\n")
            holder.stdin.close()
        holder.wait(10)
    done = skein("resume", folder.name, cwd=sample)
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads((folder / "run.json").read_text())["status"] == "passed"
    assert calls(folder, "gitlab", "post_note") == 1
