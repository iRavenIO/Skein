"""A record of `ONCE` belongs to the job that wrote it: an `OTHERWISE` settles or frees a lost
answer, never a record that another run may still work on."""

import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.storage import once
from skein.testing import switches
from tests.features.test_v0100_once import AGAIN, CALL, flow, root, run  # noqa: F401
from tests.features.test_v070_once import lines, records
from tests.support.resume import cut, resume
from tests.support.v021 import journal

# Only a folder has the runs beside the records. With a store elsewhere the record of a run that
# has ended stays as it is, like one of a run that works (docs/20 · A lost answer).
SEEN = not os.environ.get(switches.STORE)

STOPS = '''from skein import Result, then


@then("the step says that it was stopped", outputs={"id": str})
def stopped(ctx):
    """It knows what it did: this is no lost answer."""
    return Result(1, reason="interrupted", message="cancelled")
'''


def put(root: Path, name: str = "sent", **more: Any) -> dict[str, Any]:  # noqa: F811
    """The record of a job of another run, which has started the line and sends still."""
    key = ("shop", "Test", name, "ann")
    record = once.OnceRecord(
        key, "started", "run-b", 1, job="run-b/1/run/1", at="2026-12-24T10:00:00+00:00", **more
    )
    path = root / ".runs/once" / f"{once.key_hash(key)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record.to_json()))
    return record.to_json()


@pytest.mark.parametrize("how", ["found", "skip", "missing", "again"])
def test_another_run_works_on_it(root: Path, how: str) -> None:  # noqa: F811
    before = put(root)
    body = AGAIN if how == "again" else flow("mail lost", how)
    for _ in range(2):
        done = run(root, body)
        assert done.status == ("passed" if how in ("found", "skip") else "failed"), done.explain()
        assert records(root) == [before]
    assert lines(root, "sent.txt") == []  # nothing is done beside the other run
    assert all(line.startswith("False ") for line in lines(root, "looked.txt"))
    log = done.dir / "skein.log"
    said = log.exists() and "another run may still work on it" in log.read_text()
    assert said == (how == "found")  # the only one that has something to write


def test_a_lost_answer_of_another_run_is_settled(root: Path) -> None:  # noqa: F811
    put(root, lost=True)
    assert run(root, flow("mail lost", "found")).status == "passed"
    (record,) = records(root)
    assert (record["state"], record["outputs"]) == ("done", {"id": "found"})
    assert lines(root, "looked.txt")[0].startswith("True ") and lines(root, "sent.txt") == []


def end(root: Path, status: str, *events: str) -> None:  # noqa: F811
    """The other run has this status now, and these are the last records of its journal."""
    path = root / ".runs/run-b/run.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": "run-b", "status": status}))
    said = ["run.started", *(events or ("run.finished",))]
    text = "".join(json.dumps({"type": one}) + "\n" for one in said)
    (path.parent / "journal.jsonl").write_text(text)


@pytest.mark.parametrize("status", ["passed", "failed"])
@pytest.mark.parametrize("how", ["found", "skip", "again"])
def test_the_other_run_has_ended(root: Path, status: str, how: str) -> None:  # noqa: F811
    """Its job was killed and could not say it, but no job of it works any more."""
    before = put(root)
    end(root, status)
    body = AGAIN if how == "again" else flow("mail lost", how)
    assert run(root, body).status == ("failed" if how == "again" else "passed")
    if not SEEN:
        assert records(root) == [before] and lines(root, "sent.txt") == []
        return
    assert [one["state"] for one in records(root)] == ([] if how == "again" else ["done"])
    if how != "again":
        assert run(root, body).status == "passed"
        assert len(lines(root, "looked.txt")) == 1  # the second run has nothing to settle


@pytest.mark.parametrize("how", ["found", "again"])
@pytest.mark.parametrize(
    ("status", "event"),
    [
        ("running", "step.started"),
        ("paused", "run.paused"),
        ("failed", "step.started"),  # Ctrl-C, or the engine broke: a job may work still
        ("failed", "run.resumed"),  # and somebody went on with it: run.json says failed all along
    ],
)
def test_the_other_run_may_go_on(root: Path, status: str, event: str, how: str) -> None:  # noqa: F811
    before = put(root)
    end(root, status, event)
    run(root, AGAIN if how == "again" else flow("mail lost", how))
    assert records(root) == [before] and lines(root, "sent.txt") == []


def test_a_call_whose_run_has_ended(root: Path) -> None:  # noqa: F811
    before = put(root, "Handle")
    end(root, "failed")
    assert run(root, CALL).status == "passed"
    (record,) = records(root)
    if not SEEN:
        assert record == before and lines(root, "sent.txt") == []
        return
    assert record["state"] == "done" and lines(root, "sent.txt") == []


def test_a_call_that_another_run_is_in(root: Path) -> None:  # noqa: F811
    before = put(root, "Handle")
    done = run(root, CALL)
    assert done.status == "passed" and done.outputs("got") == {"id": "found"}, done.explain()
    assert records(root) == [before] and lines(root, "sent.txt") == []
    assert lines(root, "looked.txt")[0].startswith("False ")


def test_a_step_that_says_interrupted_has_no_lost_answer(root: Path) -> None:  # noqa: F811
    """Its record is gone, so a skip must not say that the thing was done."""
    (root / "steps/stops.py").write_text(STOPS)
    done = run(root, flow("the step says that it was stopped", "skip"))
    assert done.status == "passed", done.explain()
    assert records(root) == [] and lines(root, "looked.txt")[0].startswith("False ")


def test_a_key_part_says_done_only_of_a_lost_answer(root: Path) -> None:  # noqa: F811
    sk, before = Skein(root), put(root)
    assert sk.done_once("ann") == [] and records(root) == [before]
    put(root, lost=True)
    assert len(sk.done_once("ann")) == 1 and records(root)[0]["state"] == "done"


def test_a_hash_says_done_of_a_job_that_was_killed(root: Path) -> None:  # noqa: F811
    put(root)
    (record,) = Skein(root).once_records()
    assert len(Skein(root).done_once(record["hash"][:12])) == 1
    assert records(root)[0]["state"] == "done"


@pytest.mark.parametrize("how", ["found", "skip", "missing", "again"])
def test_the_engine_stopped_while_the_job_ran(root: Path, how: str) -> None:  # noqa: F811
    """The job is gone and could not say it, but the engine knows: a lost answer."""
    done = run(root, AGAIN if how == "again" else flow("mail Hi", how))
    begun = next(i for i, r in enumerate(journal(done)) if r["type"] == "attempt.started")
    job = journal(done)[begun]["job"]
    cut(done, begun + 1)
    shutil.rmtree(done.dir / job["options"]["logdir"])  # it wrote no result
    put(root)
    path = next((root / ".runs/once").glob("*.json"))
    path.write_text(json.dumps(put(root) | {"run": done.id, "job": job["job_id"]}))
    again = resume(root, done)
    assert again.status == ("passed" if how in ("found", "skip") else "failed"), again.explain()
    found = [(one["state"], one.get("lost", False)) for one in records(root)]
    wanted = {"missing": [("started", True)], "again": []}
    assert found == wanted.get(how, [("done", False)])
    if how != "again":
        assert lines(root, "looked.txt")[-1].startswith("True ")
