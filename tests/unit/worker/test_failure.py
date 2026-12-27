"""`ctx.failure` and `Skip` in the worker (T21.2)."""

from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from skein.model.job import StepJob
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.sdk.contract import step_hash
from skein.sdk.loading import load_symbol
from skein.storage.store import DirectoryStore
from skein.worker.execute import execute

SOURCE = '''
from skein import Otherwise, Result, Skip, otherwise, start, then

@otherwise("tell", outputs={"step": str, "reason": str, "message": str, "unknown": bool, "n": int})
def tell(ctx):
    """Say what failed."""
    f = ctx.failure
    return Result(0, outputs={"step": f.step, "reason": f.reason, "message": f.message,
                              "unknown": f.unknown, "n": f.attempts})

@then("look", outputs={"none": bool})
def look(ctx):
    """Say whether there is a failure."""
    return Result(0, outputs={"none": ctx.failure is None})

@otherwise("leave it", outputs={"text": str})
def leave(ctx):
    """Skip the line."""
    return Skip("not needed: " + ctx.failure.message)

@otherwise("change it")
def change(ctx):
    """Try to change the failure."""
    ctx.failure.reason = "failed"

@then("cached", cache=True, outputs={"message": str})
def cached(ctx):
    """Give the message of the failure."""
    return Result(0, outputs={"message": ctx.failure.message})

@otherwise("old skip")
def old_skip(ctx):
    """Use the skip of a START step."""
    return Result.skip("no")

@then("plain")
def plain(ctx):
    """Skip in any step."""
    return Skip("no")

@start("begin")
def begin(ctx):
    """Skip in a START step."""
    return Skip("no")

class Hooked(Otherwise):
    """Skip in a hook."""
    pattern = "hooked"
    def run(self, ctx):
        return Result.fail("no")
    def on_failure(self, ctx):
        ctx.log.info("hook: %s", ctx.failure.reason)
        return Skip("no")
'''
FAILURE = {
    "step": "answer",
    "reason": "timeout",
    "message": "no answer in 2 min",
    "unknown": False,
    "attempts": 3,
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "failure_steps.py").write_text(SOURCE)
    return tmp_path


def job(project: Path, step: str, failure: dict[str, Any] | None, **changes: Any) -> StepJob:
    cls: Any = load_symbol(f"failure_steps:{step}", project)
    fields: dict[str, Any] = dict(
        job_id="run-1/2/run/1",
        run_id="run-1",
        execution=2,
        attempt=1,
        phase="run",
        step=f"failure_steps:{step}",
        step_hash=step_hash(cls.to_def()),
        params={},
        inputs=[],
        error=None,
        drivers={},
        env={},
        secret_names=[],
        workdir="steps/0002-x/files",
        timeout_s=10,
        dry_run=False,
        failure=failure,
    )
    return StepJob(**{**fields, **changes})


def run(project: Path, *args: Any, **changes: Any) -> Result:
    return execute(job(project, *args, **changes), project, DirectoryStore(project / "run"))


def test_a_step_reads_the_failure_of_the_line(project: Path) -> None:
    result = run(project, "tell", FAILURE)
    assert result.code == 0, result.message
    assert result.outputs == {
        "step": "answer",
        "reason": "timeout",
        "message": "no answer in 2 min",
        "unknown": False,
        "n": 3,
    }


def test_it_is_none_anywhere_else(project: Path) -> None:
    assert run(project, "look", None).outputs == {"none": True}
    assert run(project, "look", FAILURE).outputs == {"none": False}


def test_it_cannot_be_changed(project: Path) -> None:
    result = run(project, "change", FAILURE)
    assert result.code == 1 and FrozenInstanceError.__name__ != result.reason
    assert "cannot assign" in (result.message or "")


def test_skip_is_a_result_without_outputs(project: Path) -> None:
    result = run(project, "leave", FAILURE)
    assert (result.code, result.skipped, result.outputs) == (0, True, {})
    assert result.message == "not needed: no answer in 2 min"


@pytest.mark.parametrize(
    ("step", "failure", "phase"),
    [("plain", None, "run"), ("begin", None, "run"), ("Hooked", FAILURE, "on_failure")],
)
def test_skip_stands_only_under_otherwise(
    project: Path, step: str, failure: dict[str, Any] | None, phase: str
) -> None:
    result = run(project, step, failure, phase=phase)
    assert result.code == 1 and result.reason == "error" and not result.retryable
    assert "OTHERWISE" in (result.message or "")


def test_the_skip_of_a_start_step_stays_what_it_is(project: Path) -> None:
    result = run(project, "old_skip", FAILURE)
    assert result.code == 1 and "Skip" in (result.message or "")


def test_a_result_under_otherwise_is_not_cached(project: Path) -> None:
    options = {"options": {"cache": True}}
    first = run(project, "cached", FAILURE, **options)
    second = run(project, "cached", {**FAILURE, "message": "another"}, **options)
    assert (first.outputs, second.outputs) == (
        {"message": "no answer in 2 min"},
        {"message": "another"},
    )
    assert not second.cached


def test_the_job_file_of_any_other_line_is_as_before(project: Path) -> None:
    assert "failure" not in to_json(job(project, "look", None))
    made = job(project, "tell", FAILURE)
    assert from_json(StepJob, to_json(made)) == made
