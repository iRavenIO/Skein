import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from skein.env.masking import Masker
from skein.executors.local import KILL_GRACE_S
from skein.model.job import StepJob
from skein.model.serialize import to_json
from skein.storage.store import DirectoryStore
from skein.worker import __main__ as worker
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


class _SlowMasker(Masker):
    def mask(self, text: str) -> str:
        time.sleep(0.2)  # how slow the relay is, not how the test is ordered
        return super().mask(text)


def test_a_slow_relay_loses_nothing(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    log = tmp_path / "step.log"
    # All lines together take longer than the limit; each one takes a tenth of it.
    with _masked_output(_SlowMasker(["secret-value"]), log, limit=2):
        os.write(1, b"".join(b"%d secret-value\n" % n for n in range(20)))
    expected = "".join(f"{n} ***\n" for n in range(20))
    assert capfd.readouterr().out == expected
    assert log.read_text() == expected


def test_a_last_line_without_an_end_comes_out_as_written(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    log = tmp_path / "step.log"
    with _masked_output(Masker(["secret-value"]), log):
        os.write(1, b"a secret-value\n\nthe end: secret-value")
    assert capfd.readouterr().out == "a ***\n\nthe end: ***"
    assert log.read_bytes() == b"a ***\n\nthe end: ***"


def _child(script: str) -> subprocess.Popen[bytes]:
    """A child of the step that says on a pipe of its own that it is under way."""
    child = subprocess.Popen(
        [sys.executable, "-c", "import os, sys\n" + script],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert child.stderr is not None
    assert child.stderr.read(1) == b"!"
    return child


def _end(child: subprocess.Popen[bytes]) -> None:
    child.kill()
    child.wait(timeout=30)
    for stream in (child.stdin, child.stderr):
        assert stream is not None
        stream.close()


def test_a_child_that_holds_the_pipe_does_not_keep_the_job(
    capfd: pytest.CaptureFixture[str],
) -> None:
    child = None
    try:
        with _masked_output(Masker(["secret-value"])):
            child = _child("os.write(2, b'!')\nsys.stdin.read()")
            os.write(1, b"done\n")
        assert child.poll() is None
        assert capfd.readouterr().out == "done\n"
    finally:
        if child is not None:
            _end(child)


def test_a_child_that_writes_for_ever_does_not_keep_the_job(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    log = tmp_path / "step.log"
    child = None
    try:
        with _masked_output(Masker(["secret-value"]), log):
            os.write(1, b"done\n")
            # Its writes end in the middle of a line, so the mark lands in one.
            child = _child(
                "os.write(1, b'child\\n')\nos.write(2, b'!')\n"
                "while True:\n    os.write(1, b'more\\nand ')"
            )
        assert child.poll() is None
        out = capfd.readouterr().out
        assert out.startswith("done\nchild\n")
        assert "skein" not in out
        assert log.read_text() == out
    finally:
        if child is not None:
            _end(child)


def test_output_dropped_at_a_full_sink_is_said_in_the_log(tmp_path: Path) -> None:
    log = tmp_path / "step.log"
    read_end, write_end = os.pipe()  # the console, which nobody reads
    script = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from skein.env.masking import Masker\n"
        "from skein.worker.__main__ import _masked_output\n"
        "with _masked_output(Masker(['secret-value']), Path(sys.argv[1]), limit=2):\n"
        "    os.write(1, (b'x' * 99 + b'\\n') * 1200)\n"
    )
    child = subprocess.Popen([sys.executable, "-c", script, str(log)], stdout=write_end)
    try:
        assert child.wait(timeout=30) == 0
        lines = log.read_text().splitlines()
        assert lines[-1].startswith("skein worker: output of this step was dropped")
        assert set(lines[:-1]) == {"x" * 99}
    finally:
        child.kill()
        for end in (read_end, write_end):
            os.close(end)


@pytest.mark.parametrize(
    "start", [b"secret-va", b"p\\xe455wort-geh"], ids=["as written", "as ascii writes it"]
)
def test_a_secret_cut_off_while_a_child_holds_the_pipe_is_masked(
    start: bytes, capfd: pytest.CaptureFixture[str]
) -> None:
    child = None
    try:
        with _masked_output(Masker(["secret-value", "p\xe455wort-geheim"]), grace=0.2):
            child = _child("os.write(2, b'!')\nsys.stdin.read()")
            os.write(1, b"token=" + start)
        assert capfd.readouterr().out == "token=***"
    finally:
        if child is not None:
            _end(child)


def test_a_last_line_that_looks_like_the_start_of_a_secret_stays_without_a_child(
    capfd: pytest.CaptureFixture[str],
) -> None:
    with _masked_output(Masker(["test-key-99"]), grace=30):
        os.write(1, b"run the test")
    assert capfd.readouterr().out == "run the test"


@pytest.mark.parametrize(
    ("secrets", "text"),
    [
        (["abcd-1234-xyz-abcd"], "abcd-1234-xyz-abcd"),
        (["hunter2-9911-pass", "passphrase-77"], "hunter2-9911-pass"),
    ],
)
def test_a_whole_secret_that_ends_like_the_start_of_one_is_masked_whole(
    secrets: list[str], text: str
) -> None:
    assert Masker(secrets).mask_cut(f"is {text}") == "is ***"


def test_a_step_may_close_its_output(capfd: pytest.CaptureFixture[str]) -> None:
    with _masked_output(Masker(["secret-value"])):
        os.write(1, b"done\n")
        os.close(1)
    assert capfd.readouterr().out == "done\n"


def test_text_left_in_the_buffer_of_a_closed_output_is_masked(tmp_path: Path) -> None:
    # In a process of its own: there stdout keeps the text back, as in a worker.
    log = tmp_path / "step.log"
    code = (
        "import os, pathlib\n"
        "from skein.env.masking import Masker\n"
        "from skein.worker.__main__ import _masked_output\n"
        f"with _masked_output(Masker(['secret-value']), pathlib.Path({str(log)!r})):\n"
        "    print('the secret-value')\n"
        "    os.close(1)\n"
        "print('after')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.decode().split() == ["the", "***", "after"]
    assert log.read_text(encoding="utf-8").split() == ["the", "***"]


def test_a_step_may_point_its_output_elsewhere(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    own = tmp_path / "own"
    with _masked_output(Masker(["secret-value"])), own.open("wb") as stream:
        os.write(1, b"done\n")
        os.dup2(stream.fileno(), 1)
        os.write(1, b"mine\n")
    assert own.read_bytes() == b"mine\n"
    assert capfd.readouterr().out == "done\n"


class _HeldMasker(Masker):
    """Masks the line `last` only when the test lets it."""

    def __init__(self) -> None:
        super().__init__(["secret-value"])
        self.go = threading.Event()

    def mask(self, text: str) -> str:
        if text.startswith("last"):
            assert self.go.wait(timeout=30)
        return super().mask(text)


@pytest.mark.skipif(sys.platform == "win32", reason="no non-blocking pipes before 3.12")
def test_a_full_non_blocking_pipe_still_takes_the_mark(
    capfd: pytest.CaptureFixture[str],
) -> None:
    masker = _HeldMasker()
    release = threading.Timer(1, masker.go.set)  # how slow the relay is
    with _masked_output(masker):
        os.write(1, b"last\n")
        os.set_blocking(1, False)
        with pytest.raises(BlockingIOError):
            while True:
                os.write(1, b"x\n")
        release.start()
    out = capfd.readouterr().out
    assert out.startswith("last\nx\n")
    assert "skein" not in out


def test_output_dropped_while_the_job_stops_waiting_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    masker = _HeldMasker()
    before = set(threading.enumerate())

    class Stop(threading.Event):
        """The first one stops the writing: the relay then goes on and ends at once."""

        first: threading.Event | None = None

        def __init__(self) -> None:
            super().__init__()
            Stop.first = Stop.first or self

        def set(self) -> None:
            super().set()
            if self is Stop.first:
                masker.go.set()
                for thread in set(threading.enumerate()) - before:
                    thread.join(timeout=10)

    names = {name: getattr(threading, name) for name in ("Lock", "Thread", "Timer")}
    monkeypatch.setattr(worker, "threading", SimpleNamespace(Event=Stop, **names))
    log = tmp_path / "step.log"
    with _masked_output(masker, log, limit=0.5):
        os.write(1, b"last\n")
    assert log.read_text().startswith("skein worker: output of this step was dropped")
    assert "last" not in capfd.readouterr().out


def test_a_stuck_sink_ends_before_a_cancelled_job_is_killed() -> None:
    assert worker.STALL_LIMIT + worker.NOTE_WAIT < 4 < KILL_GRACE_S
