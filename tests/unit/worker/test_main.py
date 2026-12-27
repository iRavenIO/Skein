import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from skein.env.masking import Masker
from skein.model.job import StepJob
from skein.model.serialize import to_json
from skein.storage.store import DirectoryStore
from skein.worker.__main__ import _masked_output, find_job, main

STEPS = '''from skein import Result, then


@then("echo", outputs={"text": str}, env=["API_TOKEN:secret"])
def echo(ctx):
    """Echo the token."""
    ctx.log.info("token %s", ctx.env["API_TOKEN"])
    return Result(0, outputs={"text": "token " + ctx.env["API_TOKEN"]})
'''

TOKEN = "changeme-placeholder-token"


def job(root: Path, project: Path) -> StepJob:
    from skein import Skein

    sk = Skein(project)
    (step,) = [s for s in sk.registry.sources.all() if s.name == "echo"]
    from skein.sdk.contract import step_hash

    return StepJob(
        "run-1/1/run/1",
        "run-1",
        1,
        1,
        "run",
        step.id,
        step_hash(step),
        {},
        [],
        None,
        {},
        {"API_TOKEN": "SOURCE_TOKEN"},
        ["API_TOKEN"],
        "steps/0001-echo/files",
        30,
        False,
        options={"logdir": "steps/0001-echo/attempt-1", "step_source": "steps"},
    )


def setup(tmp_path: Path) -> tuple[Path, DirectoryStore, StepJob]:
    project = tmp_path / "project"
    (project / "steps").mkdir(parents=True)
    (project / "steps/echo.py").write_text(STEPS)
    (project / "skein.toml").write_text("")
    store = DirectoryStore(tmp_path / "runs/run-1")
    built = job(tmp_path, project)
    store.write_bytes("steps/0001-echo/attempt-1/job.json", json.dumps(to_json(built)).encode())
    return project, store, built


def test_the_worker_runs_a_job_and_masks_secrets(tmp_path: Path) -> None:
    project, store, built = setup(tmp_path)
    env = {**os.environ, "SOURCE_TOKEN": TOKEN}
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "skein.worker",
            built.job_id,
            "--project",
            str(project),
            "--store",
            f"file://{tmp_path / 'runs'}",
        ],
        env=env,
        cwd=project,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(store.read_bytes("steps/0001-echo/attempt-1/result.json"))
    assert result["code"] == 0 and result["outputs"] == {"text": "token ***"}
    log = store.read_bytes("steps/0001-echo/attempt-1/step.log").decode()
    assert TOKEN not in log and "token ***" in log
    assert "secret value" in log


def test_find_job_and_a_missing_job(tmp_path: Path) -> None:
    project, store, built = setup(tmp_path)
    assert find_job(store, built.job_id) == "steps/0001-echo/attempt-1/job.json"
    code = main(["run-1/2/run/1", "--project", str(project), "--store", f"file://{tmp_path}/runs"])
    assert code == 2


def test_a_child_that_holds_the_pipe_writes_to_no_closed_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed: list[object] = []
    monkeypatch.setattr(threading, "excepthook", failed.append)
    before = set(threading.enumerate())
    late = [sys.executable, "-c", "import time; time.sleep(3); print('late')"]
    with _masked_output(Masker(["secret-value"]), may_grow=True):
        child = subprocess.Popen(late)
    # These get the descriptor numbers that were just closed.
    others = [(tmp_path / f"other-{n}").open("wb") for n in range(4)]
    try:
        child.wait(timeout=30)
        for thread in set(threading.enumerate()) - before:
            thread.join(timeout=10)
        assert [(tmp_path / f"other-{n}").read_bytes() for n in range(4)] == [b""] * 4
        assert failed == []
    finally:
        for stream in others:
            stream.close()


def test_a_worker_ends_when_nobody_reads_its_output() -> None:
    read_end, write_end = os.pipe()  # the output, which nobody reads
    told, tell = os.pipe()
    script = (
        "import os\n"
        "from skein.env.masking import Masker\n"
        "from skein.worker.__main__ import _masked_output\n"
        "with _masked_output(Masker(['secret-value'])):\n"
        "    os.write(1, (b'x' * 99 + b'\\n') * 1200)\n"  # more than one pipe holds, less than two
        f"os.write({tell}, b'ended')\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=write_end,
        stderr=write_end,
        pass_fds=(tell,),
    )
    try:
        os.close(tell)
        assert child.wait(timeout=30) == 0
        assert os.read(told, 10) == b"ended"
    finally:
        child.kill()
        for end in (read_end, write_end, told):
            os.close(end)
