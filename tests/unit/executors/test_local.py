import dataclasses
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import skein
from skein import Skein
from skein.engine.runtime import EngineRuntime
from skein.executors.local import LocalExecutor
from skein.model.context import RunContext
from skein.model.job import StepJob
from skein.model.serialize import to_json
from skein.storage.layout import RunLayout
from skein.storage.store import DirectoryStore

STEPS = '''import os
import subprocess
import sys
import time
from pathlib import Path

from skein import Result, then


@then("probe env", outputs={"names": str, "seen": str}, env=["VISIBLE"])
def probe(ctx):
    """Report the environment."""
    seen = ctx.env.get("VISIBLE", "") + "|" + ctx.env.get("SEEN_AS", "")
    return Result(0, outputs={"names": ",".join(sorted(os.environ)), "seen": seen})


@then("hang with a child")
def hang(ctx):
    """Start a child process, then hang."""
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path("child.pid").write_text(str(child.pid))
    print("started", flush=True)
    time.sleep(60)


@then("crash")
def crash(ctx):
    """Exit at once."""
    os._exit(9)


@then("talk")
def talk(ctx):
    """Write to stdout and to the step log."""
    print("to stdout", flush=True)
    ctx.log.info("to the log")
'''


@dataclass
class Frame:
    ctx: RunContext
    scenario: str = "Main"
    frame_id: str = "root"
    activation: str = "root"


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/probe.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    return Skein(tmp_path)


def prepared(project: Skein, line: str) -> tuple[EngineRuntime, StepJob, LocalExecutor]:
    feature = Path(project.root) / "test.skein"
    feature.write_text(f"FLOW: T\n  SCENARIO: Main\n    THEN {line}\n")
    planned = project.plan(feature)
    assert planned.plan is not None and not planned.problems, planned.problems
    executor = LocalExecutor()
    store = DirectoryStore(Path(project.root) / ".runs/run-1")
    rt = EngineRuntime(
        planned.plan, project.registry, RunLayout("run-1", store), {"local": executor}
    )
    frame = Frame(RunContext("run-1"))
    rt.begin_line(rt.plan.lines[0], frame)
    return rt, rt.build_job(rt.plan.lines[0], frame), executor


def test_a_job_runs_with_only_its_declared_variables(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNDECLARED_PARENT_VARIABLE", "leak")
    monkeypatch.setenv("VISIBLE", "from-shell")
    rt, job, executor = prepared(project, "probe env")
    executor.environment = {"VISIBLE": "yes", "SOURCE_VAR": "mapped", "OTHER": "no"}
    job = dataclasses.replace(job, env={**job.env, "SEEN_AS": "SOURCE_VAR"})
    result = executor.wait(executor.submit(job))
    assert result.code == 0, result.message
    names = set(result.outputs["names"].split(","))
    assert {"VISIBLE", "SOURCE_VAR", "PATH"} <= names
    assert not names & {"UNDECLARED_PARENT_VARIABLE", "OTHER", "SEEN_AS"}
    assert result.outputs["seen"] == "yes|mapped"
    assert rt.store.exists("steps/0001-probe/attempt-1/result.json")


def test_the_modules_of_the_person_come_before_the_installed_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same order as in the engine, so a line loads the module that the engine loads."""
    installed = str(Path(skein.__file__).resolve().parents[1])
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(["/one", "/two"]))
    assert LocalExecutor().base_env()["PYTHONPATH"].split(os.pathsep) == ["/one", "/two", installed]
    monkeypatch.delenv("PYTHONPATH")
    assert LocalExecutor().base_env()["PYTHONPATH"] == installed


def test_timeout_kills_the_whole_group(project: Skein) -> None:
    _, job, executor = prepared(project, "hang with a child")
    job = dataclasses.replace(job, timeout_s=1.5)
    handle = executor.submit(job)
    pid = Path(project.root) / "child.pid"
    deadline = time.monotonic() + 30
    while not (pid.exists() and pid.read_text()):
        assert time.monotonic() < deadline, "the worker does not start"
        time.sleep(0.05)
    started = time.monotonic()
    result = executor.wait(handle)
    assert result.reason == "timeout" and time.monotonic() - started < 30
    child = int(pid.read_text())
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and _alive(child):
        time.sleep(0.05)
    assert not _alive(child)


def test_a_worker_that_dies_is_reported_as_crashed(project: Skein) -> None:
    _, job, executor = prepared(project, "crash")
    result = executor.wait(executor.submit(job))
    assert result.reason == "crashed" and "9" in (result.message or "")
    assert result.retryable


def test_logs_capture_stdout_and_the_step_log(project: Skein) -> None:
    _, job, executor = prepared(project, "talk")
    handle = executor.submit(job)
    assert executor.wait(handle).code == 0
    lines = "\n".join(executor.logs(handle))
    assert "to stdout" in lines and "to the log" in lines


def test_a_job_is_never_started_twice(project: Skein) -> None:
    _, job, executor = prepared(project, "talk")
    first = executor.wait(executor.submit(job))
    again = LocalExecutor()
    assert executor.run is not None
    again.prepare(executor.run)
    handle = again.submit(job)
    assert handle.pid is None and again.wait(handle) == first


def test_find_a_live_and_a_dead_job(project: Skein) -> None:
    rt, job, executor = prepared(project, "hang with a child")
    handle = executor.submit(job)
    record: dict[str, Any] = {"executor": "local", "job": to_json(job)}
    rt.journal.append("attempt.started", job_id=job.job_id, locator=handle.locator, **record)
    assert executor.run is not None
    other = LocalExecutor()
    other.prepare(executor.run)
    found = other.find(job.job_id)
    assert found is not None and found.pid == handle.pid
    other.cancel(found)
    assert other.wait(found).reason == "interrupted"
    executor.wait(handle)
    late = LocalExecutor()
    late.prepare(executor.run)
    assert late.find(job.job_id) is None
    assert late.find("run-1/9/run/1") is None


def test_find_a_job_whose_pid_was_never_journaled(project: Skein) -> None:
    """The engine died after the worker started and before the second `attempt.started`."""
    rt, job, executor = prepared(project, "hang with a child")
    handle = executor.submit(job)
    # Only the first record, the one written before the submit: no locator.
    rt.journal.append(
        "attempt.started", job_id=job.job_id, locator=None, executor="local", job=to_json(job)
    )
    assert executor.run is not None
    other = LocalExecutor()
    other.prepare(executor.run)
    found = other.find(job.job_id)
    assert found is not None and found.pid == handle.pid
    other.cancel(found)
    assert other.wait(found).reason == "interrupted"
    executor.wait(handle)
    late = LocalExecutor()
    late.prepare(executor.run)
    assert late.find(job.job_id) is None


def test_inline_cannot_be_configured(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text('[executors.fast]\ntype = "inline"\n')
    problems = Skein(tmp_path).problems
    assert any("inline executor is for tests" in p.message for p in problems)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return done == 0


def test_a_worker_that_cannot_start_leaves_no_open_log(
    project: Skein, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VISIBLE", "yes")
    _, job, executor = prepared(project, "probe env")
    logs: list[Any] = []

    def refuse(*args: Any, stdout: Any, **options: Any) -> None:
        logs.append(stdout)
        raise OSError("no more processes")

    monkeypatch.setattr("skein.executors.local.subprocess.Popen", refuse)
    with pytest.raises(OSError, match="no more processes"):
        executor.submit(job)
    assert [log.closed for log in logs] == [True]
