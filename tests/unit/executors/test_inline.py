import dataclasses
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from skein.executors.inline import InlineExecutor
from skein.model.job import RunInfo
from skein.model.result import Result
from tests.unit.worker.test_execute import SOURCE, job


def executor(tmp_path: Path) -> InlineExecutor:
    (tmp_path / "worker_steps.py").write_text(SOURCE)
    inline = InlineExecutor()
    inline.prepare(RunInfo("run-1", str(tmp_path), "file://runs"))
    return inline


def test_submit_wait_files_logs_and_single_submission(tmp_path: Path) -> None:
    inline = executor(tmp_path)
    submitted = job(tmp_path)
    handle = inline.submit(submitted)
    assert inline.submit(submitted) is handle
    result = inline.wait(handle)
    assert result.outputs == {"value": 42}
    assert inline.wait(handle) == result
    folder = tmp_path / "runs/run-1/steps/0001-work/attempt-1"
    assert json.loads((folder / "job.json").read_text())["job_id"] == submitted.job_id
    assert json.loads((folder / "result.json").read_text())["outputs"] == {"value": 42}
    assert list(inline.logs(handle)) == ["value 42"]
    assert inline.find(submitted.job_id) is None
    with pytest.raises(ValueError, match="different data"):
        inline.submit(dataclasses.replace(submitted, params={"value": 99}))


def test_timeout_does_not_get_overwritten_by_late_result(tmp_path: Path, monkeypatch: Any) -> None:
    inline = executor(tmp_path)
    entered, release = threading.Event(), threading.Event()

    def slow(*args: Any) -> Result:
        entered.set()
        release.wait(60)
        return Result(0)

    monkeypatch.setattr("skein.executors.inline.execute", slow)
    submitted = dataclasses.replace(job(tmp_path), timeout_s=1)
    handle = inline.submit(submitted)
    assert entered.wait(30), "the thread of the step did not begin"
    assert inline.find(submitted.job_id) is handle
    try:
        assert inline.wait(handle).reason == "timeout"
    finally:
        release.set()
    assert handle.done.wait(30), "the thread of the step did not end after its release"
    assert handle.result == Result(0)
    assert inline.wait(handle).reason == "timeout"
    result = inline.read_result(submitted)
    assert result is not None
    assert result.reason == "timeout"


def test_cancel_reports_interruption(tmp_path: Path, monkeypatch: Any) -> None:
    inline = executor(tmp_path)
    release = threading.Event()
    monkeypatch.setattr(
        "skein.executors.inline.execute", lambda *args: (release.wait(1), Result(0))[1]
    )
    handle = inline.submit(job(tmp_path))
    try:
        inline.cancel(handle)
        assert inline.wait(handle).reason == "interrupted"
    finally:
        release.set()


def test_saved_result_is_used_without_rerunning(tmp_path: Path, monkeypatch: Any) -> None:
    inline = executor(tmp_path)
    submitted = job(tmp_path)
    inline.write_result(submitted, Result(0, outputs={"value": 17}))

    def must_not_run(*args: Any) -> Result:
        raise AssertionError("saved job ran again")

    monkeypatch.setattr("skein.executors.inline.execute", must_not_run)
    assert inline.wait(inline.submit(submitted)).outputs == {"value": 17}


def test_prepare_required(tmp_path: Path) -> None:
    (tmp_path / "worker_steps.py").write_text(SOURCE)
    with pytest.raises(RuntimeError, match="prepare"):
        InlineExecutor().submit(job(tmp_path))


def test_steps_and_masking_read_the_same_resolved_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A value from an env file is in the resolved environment, not in os.environ."""
    monkeypatch.delenv("FILE_TOKEN", raising=False)
    monkeypatch.delenv("FILE_PLAIN", raising=False)
    inline = executor(tmp_path)
    inline.environment = {"FILE_TOKEN": "token-from-the-env-file", "FILE_PLAIN": "plain-value"}
    submitted = dataclasses.replace(
        job(tmp_path, "identity"),
        env={"TOKEN": "FILE_TOKEN", "PLAIN": "FILE_PLAIN"},
        secret_names=["TOKEN"],
        options={"logdir": "steps/0001-work/attempt-1"},
    )
    result = inline.wait(inline.submit(submitted))
    assert result.code == 0, result.message
    assert result.outputs["env"] == {"TOKEN": "***", "PLAIN": "plain-value"}


def test_a_log_with_bytes_that_are_no_text(tmp_path: Path) -> None:
    found = executor(tmp_path)
    handle = found.submit(job(tmp_path))
    found.wait(handle)
    assert found.store is not None
    found.store.write_bytes(f"{found.job_dir(handle.job)}/step.log", b"a\xff\n")
    assert list(found.logs(handle)) == ["a\ufffd"]
