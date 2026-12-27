"""`ONCE` with resume, rerun and two runs at a time (docs/20 · `ONCE`, docs/03 · Resume)."""

import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from tests.features.test_v070_once import lines, records
from tests.support.processes import stop_all
from tests.support.v021 import write

DRIVER = '''import time
from pathlib import Path

from skein import Driver, capability


class Mail(Driver):
    """Sends mails."""

    @capability()
    def send(self, to: str) -> int:
        """Send a mail; it takes long while the file `slow` is there."""
        with Path("sent.txt").open("a") as stream:
            stream.write(to + "\\n")
        while Path("slow").exists():
            time.sleep(0.02)
        return len(Path("sent.txt").read_text().splitlines())
'''
STEPS = '''from pathlib import Path

from skein import Result, then


@then("mail to {to}", drivers={"mail": ["send"]}, outputs={"n": int})
def mail(ctx, to):
    """Send a mail."""
    return Result(0, outputs={"n": ctx.drivers.mail.send(to)})


@then("note {text}", outputs={"text": str})
def note(ctx, text):
    """Write a note."""
    with Path("notes.txt").open("a") as stream:
        stream.write(text + "\\n")
    return Result(0, outputs={"text": text})
'''
LINE = """  THEN note before
    AS [first]
  THEN mail to {input.who}
    AS [sent]
    ONCE for the customer {input.who}
  THEN note {sent.n}
    AS [final]
"""
CALL = """  RUN [Send it]
    AS [sent]

  SCENARIO: Send it
    ONCE for the customer {input.who}
    THEN note before
      AS [first]
    THEN mail to {input.who}
      AS [mailed]
    RETURN {mailed.n} AS [n]
"""
PASSES = """  RUN [Send all]
    AS [all]

  SCENARIO OUTLINE: Send all
    THEN mail to {to}
      AS [sent]
      ONCE for the customer {to}
    RETURN {sent.n}
    PER [to] IN {input.who}
      IN PARALLEL {4}
"""
EVERY = ["a", "b", "c", "d"]


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows"):
        (tmp_path / folder).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "mails.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text(
        '[project]\nname = "shop"\n[skein]\nmax_parallel = 4\n[drivers.mail]\nuse = "mails:Mail"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


Start = Callable[[Any], "subprocess.Popen[bytes]"]


@pytest.fixture
def start(root: Path) -> Iterator[Start]:
    """Start a run in a process of its own."""
    started = []

    def run(who: Any) -> "subprocess.Popen[bytes]":
        code = (
            "import json, sys; from skein import Skein; "
            "Skein('.').run('flows/test.skein', {'who': json.loads(sys.argv[1])})"
        )
        process = subprocess.Popen([sys.executable, "-c", code, json.dumps(who)], cwd=root)
        started.append(process)
        return process

    yield run
    (root / "slow").unlink(missing_ok=True)
    for process in started:
        process.kill()
        process.wait()


def until(what: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 60
    while not what():
        assert time.monotonic() < deadline, "it takes too long"
        time.sleep(0.01)


def killed(root: Path, start: Start, who: Any) -> str:
    """Kill a run while it sends to everyone in `who`. Returns its id."""
    (root / "slow").touch()
    process = start(who)
    count = len(who) if isinstance(who, list) else 1
    until(lambda: len(lines(root, "sent.txt")) == count)
    process.kill()
    process.wait()
    # The machine stops, so its workers do too. A process that is still ending would be found by
    # the next engine as a job that runs.
    stop_all(root)
    (root / "slow").unlink()
    return next(path.parent.name for path in (root / ".runs").glob("*/journal.jsonl"))


@pytest.mark.parametrize(
    ("flow", "cut"), [(LINE, "first"), (LINE, "sent"), (CALL, "sent")], ids=["line", "at", "call"]
)
def test_a_rerun_does_not_do_it_again(root: Path, flow: str, cut: str) -> None:
    path = write(root, flow)
    first = Skein(root).run(path, {"who": "ann"})
    second = Skein(root).rerun(first.id or "", cut)
    assert second.status == "passed", second.explain()
    assert second.outputs("sent") == first.outputs("sent") == {"n": 1}
    assert lines(root, "sent.txt") == ["ann"]


def test_a_rerun_after_the_start_of_a_call(root: Path) -> None:
    """The lines before the cut are those of the engine too: the start of the call."""
    path = write(root, CALL)
    first = Skein(root).run(path, {"who": "ann"})
    second = Skein(root).rerun(first.id or "", "send_it.mailed")
    assert second.status == "passed", second.explain()
    assert second.outputs("sent") == {"n": 2} and records(root)[0]["outputs"] == {"n": 2}
    write(root, CALL.replace("for the customer {input.who}", "for all {input.who}"))
    again = Skein(root).rerun(first.id or "", "send_it.mailed")
    assert again.status == "invalid" and "P035" in again.explain()


def test_a_rerun_of_passes(root: Path) -> None:
    path = write(root, PASSES)
    first = Skein(root).run(path, {"who": EVERY})
    second = Skein(root).rerun(first.id or "", "all")
    assert second.outputs("all") == first.outputs("all"), second.explain()
    assert sorted(lines(root, "sent.txt")) == EVERY


@pytest.mark.parametrize("flow", [LINE, CALL], ids=["line", "call"])
def test_resume_after_a_kill_does_not_know(root: Path, start: Start, flow: str) -> None:
    write(root, flow)
    old = killed(root, start, "ann")
    assert [r["state"] for r in records(root)] == ["started"]
    run = Skein(root).resume(old)
    assert run.status == "failed" and "interrupted" in run.explain()
    assert lines(root, "sent.txt") == ["ann"]


def test_forget_and_a_new_run_do_it(root: Path, start: Start) -> None:
    path = write(root, LINE)
    old = killed(root, start, "ann")
    Skein(root).resume(old)
    refused = Skein(root).run(path, {"who": "ann"})
    assert refused.status == "failed" and "interrupted" in refused.explain()
    assert "skein once forget" in refused.explain() and old in refused.explain()
    assert main(["once", "forget", "ann", "--yes"]) == 0
    run = Skein(root).run(path, {"who": "ann"})
    assert run.outputs("sent") == {"n": 2}, run.explain()


@pytest.mark.parametrize("flow", [LINE, CALL], ids=["line", "call"])
def test_the_operator_says_that_it_did_not_happen(root: Path, start: Start, flow: str) -> None:
    write(root, flow)
    run = Skein(root).resume(killed(root, start, "ann"), rerun_interrupted=True)
    assert run.outputs("sent") == {"n": 2}, run.explain()
    assert [(r["state"], r["outputs"]) for r in records(root)] == [("done", {"n": 2})]


def test_passes_after_a_kill(root: Path, start: Start) -> None:
    path = write(root, PASSES)
    old = killed(root, start, EVERY)
    run = Skein(root).resume(old)
    assert run.status == "failed" and "4 of 4" in run.explain()
    assert sorted(lines(root, "sent.txt")) == EVERY
    refused = Skein(root).run(path, {"who": EVERY})
    assert refused.status == "failed" and sorted(lines(root, "sent.txt")) == EVERY
    assert main(["once", "forget", "sent", "--yes"]) == 0
    assert Skein(root).run(path, {"who": EVERY}).status == "passed"
    assert len(lines(root, "sent.txt")) == 8


def test_passes_the_operator_runs_again(root: Path, start: Start) -> None:
    write(root, PASSES)
    run = Skein(root).resume(killed(root, start, EVERY), rerun_interrupted=True)
    assert run.status == "passed", run.explain()
    assert {r["state"] for r in records(root)} == {"done"}
    assert len(lines(root, "sent.txt")) == 8


@pytest.mark.parametrize(
    ("flow", "who"), [(LINE, "ann"), (CALL, "ann"), (PASSES, EVERY)], ids=["line", "call", "passes"]
)
def test_a_second_run_while_the_first_one_sends(
    root: Path, start: Start, flow: str, who: Any
) -> None:
    path = write(root, flow)
    (root / "slow").touch()
    process = start(who)
    until(lambda: len(lines(root, "sent.txt")) == len(who if isinstance(who, list) else [who]))
    second = Skein(root).run(path, {"who": who})
    assert second.status == "failed", second.explain()
    assert process.poll() is None
    if flow != PASSES:
        assert "interrupted" in second.explain()
    (root / "slow").unlink()
    process.wait(60)
    assert {r["state"] for r in records(root)} == {"done"}
    third = Skein(root).run(path, {"who": who})
    assert third.status == "passed", third.explain()
    assert sorted(lines(root, "sent.txt")) == sorted(who if isinstance(who, list) else [who])


def test_two_passes_with_one_value(root: Path) -> None:
    """Both have the same run and attempt: one sends, the other one does not send too."""
    path = write(root, PASSES)
    run = Skein(root).run(path, {"who": ["ann", "ann", "bob"]})
    assert sorted(lines(root, "sent.txt")) == ["ann", "bob"], run.explain()
