"""`OTHERWISE` under a line with `ONCE`: a lost answer (Stage 21, D89)."""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.storage.once import OnceRecord, key_hash
from tests.features.test_v070_once import lines, records
from tests.features.test_v081_once_unknown import MAILS, STEPS
from tests.support.resume import cut, resume
from tests.support.v021 import journal, write

MORE = '''from pathlib import Path

from skein import File, Result, Skip, otherwise, then


@otherwise("the mail is looked up: {how}", outputs={"id": str}, retry=None)
def looked_up(ctx, how):
    """Find it, find that it does not matter, or do not find it."""
    with Path("looked.txt").open("a") as stream:
        stream.write(f"{ctx.failure.unknown} {ctx.once_key}\\n")
    if how == "skip":
        return Skip("nobody needs it")
    if how == "missing" or (how == "later" and not Path("there").exists()):
        return Result.fail("not found")
    return Result(0, outputs={"id": "found"})


@otherwise("a letter is written", outputs={"id": str, "file": File})
def letter(ctx):
    """Give a file."""
    path = Path(ctx.workdir) / "letter.txt"
    path.write_text("dear")
    return Result(0, outputs={"id": "letter", "file": File(path)})


@then("a letter for {text} is sent", drivers={"mail": ["send"]}, outputs={"id": str, "file": File})
def send_letter(ctx, text):
    """Send it."""
    return Result(0, outputs={"id": ctx.drivers.mail.send(text), "file": File("none")})


@then("{data:file} is sent", drivers={"mail": ["send"]}, outputs={"id": str}, once="{data}")
def send_file(ctx, data):
    """Send it."""
    return Result(0, outputs={"id": ctx.drivers.mail.send("lost")})


@then("{text} is noted")
def noted(ctx, text):
    """Note it."""
    with Path("noted.txt").open("a") as stream:
        stream.write(f"{text}\\n")


@then("the letter {file:file} is noted")
def noted_file(ctx, file):
    """Note what it says."""
    with Path("noted.txt").open("a") as stream:
        stream.write(file.read_text() + "\\n")
'''

LINE = """  THEN {step}
    AS [sent]
    ONCE for the customer {{input.who}}
    OTHERWISE {instead}
  THEN {{sent.id?}} is noted
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows"):
        (tmp_path / folder).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "steps/more.py").write_text(MORE)
    (tmp_path / "mails.py").write_text(MAILS)
    (tmp_path / "skein.toml").write_text(
        '[project]\nname = "shop"\n[drivers.mail]\nuse = "mails:Mail"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(root: Path, body: str, **inputs: Any) -> Any:
    return Skein(root).run(write(root, body), {"who": "ann", **inputs}, executor="inline")


def flow(step: str, how: str) -> str:
    return LINE.format(step=step, instead=f"the mail is looked up: {how}")


# -- a lost answer -------------------------------------------------------------------------------


def test_it_passes(root: Path) -> None:
    """The record is done with its outputs, so a later run neither sends nor looks."""
    for _ in range(2):
        done = run(root, flow("mail lost", "found"))
        assert done.status == "passed" and done.outputs("sent") == {"id": "found"}, done.explain()
        (record,) = records(root)
        assert (record["state"], record["outputs"]) == ("done", {"id": "found"})
        assert "lost" not in record
    assert lines(root, "sent.txt") == ["lost"] and len(lines(root, "looked.txt")) == 1
    assert lines(root, "noted.txt") == ["found", "found"]


def test_it_skips(root: Path) -> None:
    for _ in range(2):
        done = run(root, flow("mail lost", "skip"))
        assert done.status == "passed" and done.outputs("sent") == {}, done.explain()
        (record,) = records(root)
        assert (record["state"], record["outputs"], record["skipped"]) == ("done", {}, True)
    assert lines(root, "sent.txt") == ["lost"] and len(lines(root, "looked.txt")) == 1


def test_a_skipped_record_takes_no_route(root: Path) -> None:
    body = (
        "  THEN mail lost\n    AS [sent]\n    ONCE {input.who}\n"
        "    OTHERWISE the mail is looked up: skip\n"
        '    ON [id = "x"]\n      GO to [Other]\n  THEN on is noted\n    AS [here]\n'
        "  SCENARIO: Other\n    THEN other is noted\n"
    )
    for _ in range(2):
        done = run(root, body)
        assert done.status == "passed", done.explain()
    assert lines(root, "noted.txt") == ["on", "on"]


def test_it_fails_and_a_later_run_only_looks_again(root: Path) -> None:
    for number in (1, 2):
        done = run(root, flow("mail lost", "later"))
        assert done.status == "failed" and done.failure.reason == "interrupted"
        (record,) = records(root)
        assert (record["state"], record["lost"]) == ("started", True)
        assert lines(root, "sent.txt") == ["lost"] and len(lines(root, "looked.txt")) == number
    (root / "there").touch()
    done = run(root, flow("mail lost", "later"))
    assert done.status == "passed" and done.outputs("sent") == {"id": "found"}
    assert run(root, flow("mail lost", "later")).status == "passed"
    assert lines(root, "sent.txt") == ["lost"] and len(lines(root, "looked.txt")) == 3
    assert records(root)[0]["state"] == "done"


def test_the_step_has_the_key(root: Path) -> None:
    run(root, flow("mail lost", "found"))
    (record,) = Skein(root).once_records()
    assert lines(root, "looked.txt") == [f"True {record['hash']}"]


def test_a_file_as_the_key(root: Path) -> None:
    """Only a worker reads the file; the key is the same for the line, the step and the record."""
    (root / "a.txt").write_text("text")
    body = "  THEN a.txt is sent\n    AS [sent]\n    ONCE\n"
    body += "    OTHERWISE the mail is looked up: found\n"
    for _ in range(2):
        assert run(root, body).status == "passed"
    (record,) = Skein(root).once_records()
    assert record["state"] == "done" and lines(root, "looked.txt") == [f"True {record['hash']}"]
    assert lines(root, "sent.txt") == ["lost"]


def test_the_files_of_its_outputs_are_kept(root: Path) -> None:
    body = LINE.format(step="a letter for lost is sent", instead="a letter is written")
    body += "  THEN the letter {sent.file} is noted\n"
    first = run(root, body)
    assert first.status == "passed", first.explain()
    for path in first.dir.rglob("letter.txt"):
        path.unlink()
    assert run(root, body).status == "passed"
    assert lines(root, "noted.txt") == ["letter", "dear"] * 2


# -- a failure that is not a lost answer ---------------------------------------------------------


@pytest.mark.parametrize(
    ("how", "state", "sent"), [("found", ["done"], 1), ("skip", [], 2), ("missing", [], 2)]
)
def test_a_known_failure(root: Path, how: str, state: list[str], sent: int) -> None:
    """The record goes as without an OTHERWISE, unless the flow went on with its outputs."""
    for _ in range(2):
        done = run(root, flow("mail refused", how))
        assert done.status == ("failed" if how == "missing" else "passed"), done.explain()
        assert [record["state"] for record in records(root)] == state
    assert lines(root, "sent.txt") == ["refused"] * sent
    assert lines(root, "looked.txt")[0].startswith("False ")


def test_a_value_that_is_missing_has_no_record(root: Path) -> None:
    done = run(root, flow("mail Hi", "found").replace("{input.who}", "{input.gone}"), gone="")
    assert done.status == "passed", done.explain()
    assert records(root) == [] and lines(root, "sent.txt") == []


def test_a_line_that_passes_is_as_before(root: Path) -> None:
    for _ in range(2):
        assert run(root, flow("mail Hi", "found")).outputs("sent") == {"id": "id-Hi"}
    assert lines(root, "looked.txt") == [] and lines(root, "sent.txt") == ["Hi"]


def test_a_dry_run_leaves_no_record(root: Path) -> None:
    done = Skein(root).run(
        write(root, flow("mail lost", "found")), {"who": "ann"}, executor="inline", dry_run=True
    )
    assert done.status == "passed" and records(root) == []


# -- the line is done again ----------------------------------------------------------------------

AGAIN = LINE.format(step="mail lost", instead="the line is done again")


def test_the_line_is_done_again(root: Path) -> None:
    for number in (1, 2):
        done = run(root, AGAIN)
        assert done.status == "failed" and done.failure.reason == "interrupted"
        assert records(root) == [] and lines(root, "sent.txt") == ["lost"] * number


@pytest.mark.parametrize(
    "body",
    [
        "  THEN mail lost\n    AS [sent]\n    OTHERWISE the line is done again\n",
        "  THEN mail lost\n    ONCE and never again\n    OTHERWISE the line is done again\n",
        "  RUN [A]\n    OTHERWISE the line is done again\n  SCENARIO: A\n    THEN mail Hi\n",
        "  RUN [A]\n  SCENARIO: A\n    THEN mail Hi\n    OTHERWISE the line is done again\n",
    ],
)
def test_it_stands_only_under_once(root: Path, body: str) -> None:
    (problem,) = Skein(root).plan(write(root, body)).problems
    assert problem.code == "P002" and "ONCE" in problem.message


# -- the title of a scenario ---------------------------------------------------------------------

CALL = """  RUN [Handle]
    AS [got]
  THEN {got.id} is noted
  SCENARIO: Handle
    ONCE {input.who}
    THEN mail Hi
      AS [sent]
    RETURN {sent.id} AS [id]
    OTHERWISE the mail is looked up: found
"""


def test_a_call_whose_record_is_lost(root: Path) -> None:
    """The answer of the call before was lost, so the call does not begin: only its OTHERWISE
    runs. What only says `started` may be at work (`test_v0100_once_owner.py`)."""
    first = run(root, CALL.replace("found", "missing"))
    (file,) = (root / ".runs/once").glob("*.json")
    data = json.loads(file.read_text())
    lost = {**data, "state": "started", "outputs": {}, "run": "another", "lost": True}
    file.write_text(json.dumps(lost))
    failed = run(root, CALL.replace("found", "missing"))
    assert failed.status == "failed" and json.loads(file.read_text()) == lost
    for _ in range(2):
        done = run(root, CALL)
        assert done.status == "passed" and done.outputs("got") == {"id": "found"}, done.explain()
        assert json.loads(file.read_text())["state"] == "done"
    assert lines(root, "sent.txt") == ["Hi"] and first.status == "passed"
    assert lines(root, "looked.txt") == [f"True {file.stem}"] * 2


# -- resume --------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["found", "skip", "missing"])
def test_resume_from_every_record(root: Path, how: str) -> None:
    """Wherever the engine stopped after the message went out, it goes out once, and the record
    ends as it would have."""
    body = flow("mail lost", how)
    every = journal(run(root, body))
    sent = next(i for i, r in enumerate(every) if r["type"] == "attempt.finished")
    wanted = [(r["state"], r["outputs"]) for r in records(root)]
    for keep in range(sent + 1, len(every)):
        for name in ("sent.txt", "looked.txt"):
            (root / name).unlink(missing_ok=True)
        for file in (root / ".runs/once").glob("*.json"):
            file.unlink()
        done = run(root, body)
        kept = cut(done, keep)
        again = resume(root, done, rerun_interrupted=True)
        where = f"cut after {keep}: {kept[-1]['type']}"
        assert again.status == ("failed" if how == "missing" else "passed"), where
        assert [(r["state"], r["outputs"]) for r in records(root)] == wanted, where
        assert lines(root, "sent.txt") == ["lost"], where


def test_resume_frees_the_record_when_the_step_had_ended(root: Path) -> None:
    """The engine stopped after `otherwise.finished` and before the job on the record ended."""
    done = run(root, AGAIN)
    every = journal(done)
    ended = next(i for i, r in enumerate(every) if r["type"] == "otherwise.finished")
    job = next(r["job"] for r in every if r["type"] == "attempt.started")
    key = ("shop", "Test", "sent", "ann")
    lost = OnceRecord(key, "started", done.id, 1, job=job["job_id"], lost=True, at="2026-12-24")
    file = root / ".runs/once" / f"{key_hash(key)}.json"
    for keep in range(ended + 1, len(every)):
        done = run(root, AGAIN)
        cut(done, keep)
        file.write_text(json.dumps(dataclasses.replace(lost, run=done.id).to_json()))
        assert resume(root, done).status == "failed"
        freed = every[keep - 1]["type"] == "attempt.finished"  # the job had done it before
        assert freed or records(root) == [], f"cut after {keep}: {every[keep - 1]['type']}"
