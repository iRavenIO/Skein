"""The worker without a shared folder (docs/16 · The run store, access `sync`)."""

from __future__ import annotations

import dataclasses
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.executors.local import LocalExecutor, LocalHandle
from skein.model.job import StepJob
from skein.model.serialize import to_json
from skein.sdk.contract import step_hash
from skein.testing.stores import MemoryRoot, MemoryStore
from skein.worker.__main__ import main

URL = "memory://sync"
RUN = "run-1"
FOLDER = "steps/0002-copy/attempt-1"
STEPS = '''import os
import time
from pathlib import Path

from skein import Result, then


@then("copy {source:file}", outputs={"size": int, "copy": "File"}, env=["TOKEN:secret"])
def copy(ctx, source):
    """Copy a file."""
    print("to stdout", ctx.env.get("TOKEN"), flush=True)
    ctx.log.info("to the log")
    text = source.path.read_text()
    (ctx.workdir / "copy.txt").write_text(text)
    old = ctx.workdir / "old.txt"
    if old.exists():
        old.unlink()
    from skein import File
    return Result(0, outputs={"size": len(text), "copy": File(ctx.workdir / "copy.txt")})


@then("fail")
def fail(ctx):
    """Fail."""
    raise RuntimeError("it broke")


@then("hang")
def hang(ctx):
    """Hang."""
    print("started in", Path(ctx.workdir).resolve(), flush=True)
    time.sleep(60)


@then("look", outputs={"names": str})
def look(ctx):
    """The names in the environment."""
    return Result(0, outputs={"names": ",".join(sorted(os.environ))})
'''


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    MemoryStore.roots.pop(URL, None)
    folder = tmp_path / "project"
    (folder / "steps").mkdir(parents=True)
    (folder / "steps/s.py").write_text(STEPS)
    (folder / "skein.toml").write_text("")
    monkeypatch.setenv("SKEIN_PROJECT_ROOT", str(folder))
    monkeypatch.setenv("TOKEN", "a-long-secret-token")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    (tmp_path / "temp").mkdir()
    return folder


@pytest.fixture
def remote(project: Path) -> MemoryRoot:
    return MemoryStore.root(URL)


def put_job(project: Path, remote: MemoryRoot, name: str, **changes: Any) -> StepJob:
    [step] = [s for s in Skein(project).registry.sources.all() if s.name == name]
    job = StepJob(
        f"{RUN}/2/run/1",
        RUN,
        2,
        1,
        "run",
        step.id,
        step_hash(step),
        {},
        [],
        None,
        {},
        {"TOKEN": "TOKEN"},
        ["TOKEN"],
        "steps/0002-copy/files",
        30,
        False,
        options={"logdir": FOLDER, "store": {"url": URL, "access": "sync"}},
        step_file="steps/s.py",
    )
    job = dataclasses.replace(job, **changes)
    remote.put(f"{RUN}/{FOLDER}/job.json", json.dumps(to_json(job)).encode())
    return job


def arguments() -> list[str]:
    return ["--store", URL, "--access", "sync", "--job", f"{RUN}/{FOLDER}"]


def result(remote: MemoryRoot) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(remote.get(f"{RUN}/{FOLDER}/result.json"))
    return found


COPY: dict[str, Any] = {
    "params": {"source": {"$file": "steps/0001-make/files/in.txt", "root": "run"}},
    "inputs": ["steps/0001-make/files/in.txt"],
}


def test_the_inputs_are_fetched_and_the_outputs_pushed(
    project: Path, remote: MemoryRoot, tmp_path: Path
) -> None:
    remote.put(f"{RUN}/steps/0001-make/files/in.txt", b"hello")
    remote.put(f"{RUN}/steps/0002-copy/files/old.txt", b"of the phase before")
    put_job(project, remote, "copy", **COPY)
    remote.puts.clear()
    assert main(arguments()) == 0
    found = result(remote)
    assert found["code"] == 0, found
    assert found["outputs"]["size"] == 5
    assert found["outputs"]["copy"] == {"$file": "steps/0002-copy/files/copy.txt", "root": "run"}
    assert remote.get(f"{RUN}/steps/0002-copy/files/copy.txt") == b"hello"
    assert f"{RUN}/steps/0002-copy/files/old.txt" not in remote.objects
    # Only what the job made is sent, and result.json is the last.
    assert remote.puts[0] == f"{RUN}/steps/0002-copy/files/copy.txt"
    assert remote.puts[-1] == f"{RUN}/{FOLDER}/result.json"
    assert not any(name.endswith(("in.txt", "job.json")) for name in remote.puts)
    assert list((tmp_path / "temp").glob("skein-job-*")) == []


def test_the_output_of_the_worker_is_in_the_step_log(project: Path, remote: MemoryRoot) -> None:
    remote.put(f"{RUN}/steps/0001-make/files/in.txt", b"hello")
    put_job(project, remote, "copy", **COPY)
    output, _ = worker(remote).communicate(timeout=30)
    assert b"to stdout ***" in output
    log = remote.get(f"{RUN}/{FOLDER}/step.log").decode()
    assert "to stdout ***" in log and "to the log" in log and "a-long-secret" not in log
    assert b"to the log" in remote.get(f"{RUN}/{FOLDER}/step.jsonl")


def test_a_job_that_fails_pushes_its_logs_too(project: Path, remote: MemoryRoot) -> None:
    put_job(project, remote, "fail")
    assert main(arguments()) == 0
    assert (result(remote)["code"], result(remote)["message"]) == (1, "it broke")
    assert "RuntimeError" in remote.get(f"{RUN}/{FOLDER}/step.log").decode()
    assert remote.puts[-1] == f"{RUN}/{FOLDER}/result.json"


DRIVER = '''from skein import Driver, capability


class Notes(Driver):
    """Notes."""

    @capability()
    def add(self, text: str) -> str:
        """Add a note."""
        raise NotImplementedError


class FileNotes(Notes):
    """Notes in a file."""

    def add(self, text: str) -> str:
        path = self.store.root / "notes"
        old = path.read_text() if path.exists() else ""
        path.write_text(old + text)
        return old
'''


def test_the_state_of_a_driver_comes_and_goes(project: Path, remote: MemoryRoot) -> None:
    (project / "drivers.py").write_text(DRIVER)
    (project / "steps/n.py").write_text(
        "from skein import Result, then\n\n\n"
        '@then("note", outputs={"old": str}, drivers={"notes": ["add"]})\n'
        'def note(ctx):\n    """Note."""\n'
        '    return Result(0, outputs={"old": ctx.drivers.notes.add("b")})\n'
    )
    (project / "skein.toml").write_text('[drivers.notes]\nuse = "drivers:FileNotes"\n')
    remote.put(f"{RUN}/driver-state/notes/notes", b"a")
    put_job(
        project,
        remote,
        "note",
        step_file="steps/n.py",
        inputs=["driver-state/notes"],
        drivers={
            "notes": {
                "binding": "notes",
                "use": "drivers:FileNotes",
                "capabilities": ["add"],
                "state": "driver-state/notes",
                "settings": {"max_concurrent": 1},
            }
        },
    )
    assert main(arguments()) == 0
    assert result(remote)["outputs"] == {"old": "a"}, result(remote)["message"]
    assert remote.get(f"{RUN}/driver-state/notes/notes") == b"ab"
    assert not any(".slots" in key for key in remote.objects)
    assert b"add" in remote.get(f"{RUN}/{FOLDER}/calls.jsonl")


def worker(remote: MemoryRoot, *more: str) -> subprocess.Popen[bytes]:
    env = {**os.environ, "SKEIN_STORE_SETTINGS": json.dumps({"settings": remote.worker_settings()})}
    env["TMPDIR"] = str(tempfile.tempdir)
    command = [sys.executable, "-m", "skein.worker", *arguments(), *more]
    return subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGKILL])
def test_a_killed_job_has_no_result(
    project: Path, remote: MemoryRoot, tmp_path: Path, number: int
) -> None:
    put_job(project, remote, "hang")
    process = worker(remote)
    assert process.stdout is not None
    assert b"started in" in process.stdout.readline()
    process.send_signal(number)
    assert process.wait(20) != 0
    process.stdout.close()
    assert f"{RUN}/{FOLDER}/result.json" not in remote.objects
    left = list((tmp_path / "temp").glob("skein-job-*"))
    if number == signal.SIGTERM:  # it still sends its logs and tidies up
        assert b"started in" in remote.get(f"{RUN}/{FOLDER}/step.log")
        assert left == []


def test_a_step_does_not_see_how_the_store_is_opened(project: Path, remote: MemoryRoot) -> None:
    put_job(project, remote, "look")
    process = worker(remote)
    output, _ = process.communicate(timeout=30)
    assert process.returncode == 0, output
    names = result(remote)["outputs"]["names"].split(",")
    assert "TOKEN" in names and "SKEIN_STORE_SETTINGS" not in names


def test_a_job_that_is_not_there(
    project: Path, remote: MemoryRoot, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert main(arguments()) == 2
    assert "cannot read the job" in capsys.readouterr().err
    assert list((tmp_path / "temp").iterdir()) == []


def test_a_store_that_refuses_the_outputs(
    project: Path, remote: MemoryRoot, capsys: pytest.CaptureFixture[str]
) -> None:
    remote.put(f"{RUN}/steps/0001-make/files/in.txt", b"hello")
    put_job(project, remote, "copy", **COPY)
    remote.fail_next_put = "copy.txt"
    assert main(arguments()) == 3
    assert "cannot be written to the store" in capsys.readouterr().err
    assert f"{RUN}/{FOLDER}/result.json" not in remote.objects


def test_the_arguments(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for words in (
        ["--store", URL],
        ["--store", URL, "--job", "run-1"],
        ["run-1/1/run/1", "--store", URL, "--access", "sync"],
        ["--store", URL, "--job", f"{RUN}/{FOLDER}", "--access", "copy"],
    ):
        with pytest.raises(SystemExit) as ended:
            main(words)
        assert ended.value.code == 2
    capsys.readouterr()


FLOW = """FLOW: f
  WHEN make {input.word}
    AS [made]
  THEN copy {made.file}
    ONCE copied {input.word}
    AS [copy]
"""
MAKE = '''from skein import File, Result, when


@when("make {word}", outputs={"file": "File"})
def make(ctx, word):
    """Make a file."""
    (ctx.workdir / "in.txt").write_text(word)
    return Result(0, outputs={"file": File(ctx.workdir / "in.txt")})
'''


@pytest.mark.own_executor
@pytest.mark.parametrize("access", ["sync", "direct"])
def test_a_whole_run_and_its_records_of_once(
    project: Path, remote: MemoryRoot, access: str
) -> None:
    (project / "steps/m.py").write_text(MAKE)
    (project / "flows").mkdir()
    (project / "flows/f.skein").write_text(FLOW)
    (project / "skein.toml").write_text(
        f'[store]\nurl = "{URL}"\n[executors.local]\nstore = "{access}"\n'
        + ('project = "image"\n' if access == "sync" else "")
    )
    sk = Skein(project)
    first = sk.run("flows/f.skein", {"word": "hello"})
    assert first.status == "passed", (first.problems, first.failure)
    assert first.dir is not None and first.id is not None
    [record] = [k for k in remote.objects if k.startswith("once/") and k.endswith(".json")]
    assert json.loads(remote.get(record))["state"] == "done"
    [kept] = remote.list(f"{record[:-5]}.files/")
    assert kept.endswith("/0-copy.txt") and remote.get(kept) == b"hello"
    assert not (project / ".runs/once").exists()
    assert "to the log" in (first.dir / FOLDER / "step.log").read_text()
    job = json.loads(remote.get(f"{first.id}/{FOLDER}/job.json"))
    assert job["options"]["store"] == {"url": URL, "access": access}
    assert job["options"]["frame"] == "root"

    again = sk.run("flows/f.skein", {"word": "hello"})
    assert again.status == "passed", again.failure
    assert "to the log" not in "".join(
        remote.get(k).decode() for k in remote.objects if k == f"{again.id}/{FOLDER}/step.log"
    )
    assert remote.get(f"{again.id}/steps/0002-copy/files/0-copy.txt") == b"hello"
    assert [r["state"] for r in sk.once_records()] == ["done"]
    assert len(sk.forget_once("hello", dry_run=False)) == 1
    assert not any(k.startswith("once/") for k in remote.objects)


def limit_from_the_first_word(monkeypatch: pytest.MonkeyPatch) -> list[LocalHandle]:
    """Count the time limit of each attempt from when its step says that it runs, not from the
    start of its process. Return the handles of the attempts."""
    handles: list[LocalHandle] = []
    submit = LocalExecutor.submit

    def submit_and_listen(executor: LocalExecutor, job: StepJob) -> LocalHandle:
        handle = submit(executor, job)
        assert handle.process is not None and handle.log is not None
        log = Path(handle.log.name)
        deadline = time.monotonic() + 60
        while b"started in" not in log.read_bytes():
            assert handle.process.poll() is None, log.read_text()
            assert time.monotonic() < deadline, "the step did not say that it runs"
            time.sleep(0.01)
        handle.started = time.monotonic()
        handles.append(handle)
        return handle

    monkeypatch.setattr(LocalExecutor, "submit", submit_and_listen)
    return handles


def test_a_timeout_of_a_worker_elsewhere(
    project: Path, remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    handles = limit_from_the_first_word(monkeypatch)
    # A worker that is stopped sends its logs first: a slow machine gets the time for it.
    monkeypatch.setattr("skein.executors.local.KILL_GRACE_S", 30.0)
    (project / "flows").mkdir()
    (project / "flows/f.skein").write_text("FLOW: f\n  THEN hang\n    TIMEOUT 2 s\n")
    (project / "skein.toml").write_text(
        f'[store]\nurl = "{URL}"\n[executors.local]\nstore = "sync"\nproject = "image"\n'
    )
    run = Skein(project).run("flows/f.skein")
    assert run.failure is not None and run.failure.reason == "timeout", run.problems
    assert run.dir is not None and len(handles) == 3
    for attempt, handle in enumerate(handles, 1):
        # The process was ended by the time limit, not by the end of the step.
        assert handle.process is not None and handle.process.poll() not in (None, 0)
        folder = f"steps/0001-hang/attempt-{attempt}"
        assert json.loads(remote.get(f"{run.id}/{folder}/result.json"))["reason"] == "timeout"
        assert "started in" in (run.dir / folder / "step.log").read_text()
        assert "started in" in (run.dir / folder / "worker.log").read_text()
