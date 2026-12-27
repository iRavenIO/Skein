"""A run that stopped anywhere around an `OTHERWISE` goes on there (Stage 21): the engine is taken
to have died after each record of the journal in turn."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from skein.model.controls import Stop
from tests.support.otherwise import LINES, calls, flow, otherwise_project
from tests.support.resume import cut, records, resume
from tests.support.v021 import skein, write

HOW = {"help": "passed", "nothing": "passed", "bad": "failed"}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return otherwise_project(tmp_path)


def run(root: Path, body: str, **options: Any) -> Any:
    return skein(root).run(write(root, body), executor="inline", **options)


def restored(root: Path, done: Any, saved: Path) -> None:
    shutil.rmtree(done.dir)
    shutil.copytree(saved, done.dir)
    (root / "calls.txt").unlink(missing_ok=True)


def jobs(some: list[dict[str, Any]]) -> set[str]:
    """The attempts that these records say were started."""
    return {r["job_id"] for r in some if r["type"] == "attempt.started"}


def shape(every: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """What the records say, without the times and the records of a resume."""
    names = ("type", "line", "execution", "number", "status", "job_id", "reference", "outputs")
    return [
        tuple(str(record.get(name)) for name in names)
        for record in every
        if record["type"] not in ("run.resumed", "wait.checked", "run.finished")
    ]


@pytest.mark.parametrize("how", list(HOW))
@pytest.mark.parametrize("kind", list(LINES))
def test_after_every_record(root: Path, tmp_path: Path, kind: str, how: str) -> None:
    done = run(root, flow(LINES[kind][0], f"{how} is taken instead"))
    assert done.status == HOW[how], done.explain()
    every = records(done)
    saved = tmp_path / "saved"
    shutil.copytree(done.dir, saved)
    first = next(i for i, r in enumerate(every) if r["type"] == "otherwise.started")
    for keep in range(first - 1, len(every)):
        restored(root, done, saved)
        kept = cut(done, keep)
        again = resume(root, done)
        after = records(again)
        assert again.status == done.status, f"after {keep}: {again.explain()}"
        assert json.loads((again.dir / "run.json").read_text())["metrics"] == done_metrics(saved)
        if kind == "TIMEOUT" and keep <= first:
            # A wait is checked once more, also after its deadline (docs/03 · Waiting).
            assert calls(root).count("line never") <= 1, f"after {keep}"
            if done.failure is not None:
                assert again.failure.reason == "timeout" and again.failure.step == "answer"
                again = replace(again, failure=done.failure)
        else:
            assert shape(after) == shape(every), f"after {keep}"
            assert len(calls(root)) == len(jobs(every) - jobs(kept)), f"after {keep}"
            assert "line" not in {call.split()[0] for call in calls(root)}, f"after {keep}"
        if done.failure is None:
            assert again.outputs("answer") == done.outputs("answer")
        else:
            assert again.failure == done.failure


def done_metrics(saved: Path) -> dict[str, float]:
    found: dict[str, float] = json.loads((saved / "run.json").read_text())["metrics"]
    return found


@pytest.mark.parametrize("name", ["answer", "instead"])
def test_a_gate_that_said_no_is_not_asked_again(root: Path, tmp_path: Path, name: str) -> None:
    """Neither the line that was refused nor a refused step runs after a resume."""
    how = "well" if name == "answer" else "bad"
    body = flow(f"WHEN the model answers {how}", "help is taken instead")
    done = run(root, f"  BACKGROUND:\n    WATCH no {name}\n{body}")
    every = records(done)
    saved = tmp_path / "saved"
    shutil.copytree(done.dir, saved)
    started = next(i for i, r in enumerate(every) if r["type"] == "line.started")
    ends = "otherwise.finished" if name == "instead" else "line.started"
    first = next(i for i, r in enumerate(every) if r["type"] == ends)
    assert started <= first
    for keep in range(first + 1, len(every)):
        restored(root, done, saved)
        cut(done, keep)
        again = resume(root, done)
        assert again.status == done.status, f"after {keep}: {again.explain()}"
        refused = "line well" if name == "answer" else "instead help"
        assert refused not in calls(root), f"after {keep}"


def test_a_step_that_is_not_safe_is_not_done_twice(root: Path) -> None:
    """Its attempt has no result: nobody knows whether it happened, so it failed."""
    body = flow("WHEN the model answers bad", "help is put into the box")
    done = run(root, body)
    every = records(done)
    number = next(r["number"] for r in every if r["type"] == "otherwise.started")
    at = next(i for i, r in enumerate(every) if f"/{number}/run/" in str(r.get("job_id")))
    cut(done, at + 1)
    folder = done.dir / every[at]["job"]["options"]["logdir"]
    (folder / "result.json").unlink()
    again = resume(root, done)
    assert again.status == "failed" and again.failure.message == "bad answer"
    assert (root / "box.txt").read_text() == "help\n"
    done = run(root, body)
    cut(done, at + 1)
    (done.dir / every[at]["job"]["options"]["logdir"] / "result.json").unlink()
    again = resume(root, done, rerun_interrupted=True)
    assert again.status == "passed" and (root / "box.txt").read_text() == "help\n" * 3


def test_a_lost_answer_is_an_unknown_failure(root: Path) -> None:
    """The line itself is not safe, and its attempt has no result."""
    (root / "steps/puts.py").write_text(
        "from skein import Result, then\n\n\n"
        "@then('put {what}', drivers={'box': ['put']}, outputs={'text': str, 'sure': bool})\n"
        "def put(ctx, what):\n"
        '    """Put a thing into the box."""\n'
        "    ctx.drivers.box.put(what)\n"
        "    return Result(0, outputs={'text': what, 'sure': True})\n"
    )
    done = run(root, flow("THEN put a cup", "help is taken instead"))
    every = records(done)
    at = next(i for i, r in enumerate(every) if r["type"] == "attempt.started")
    cut(done, at + 1)
    (done.dir / every[at]["job"]["options"]["logdir"] / "result.json").unlink()
    again = resume(root, done)
    assert again.status == "passed", again.explain()
    assert again.outputs("answer")["text"] == "help"
    said = json.loads((root / "failure.json").read_text())
    assert said["unknown"] is True and said["reason"] == "interrupted"
    assert (root / "box.txt").read_text() == "a cup\n"


def test_rerun_from_a_later_line_keeps_it(root: Path) -> None:
    done = run(root, flow("WHEN the model answers bad", "help is taken instead"))
    (root / "calls.txt").unlink()
    again = skein(root).rerun(done.id, "5", executor="inline")
    assert again.status == "passed", again.explain()
    assert calls(root) == ["told help"]
    write(root, flow("WHEN the model answers bad", "other is taken instead"))
    refused = skein(root).rerun(done.id, "5")
    assert [p.code for p in refused.problems] == ["P035"]


def test_a_run_that_paused_after_the_line(root: Path) -> None:
    done = run(root, flow("WHEN the model answers bad", "help is taken instead"), stop=Stop.to(2))
    assert done.status == "paused" and calls(root) == ["line bad", "instead help"]
    again = resume(root, done)
    assert again.status == "passed", again.explain()
    assert calls(root) == ["line bad", "instead help", "told help"]
