"""A run whose store is not a folder: what is in the store when the engine acts, and what
happens when another engine went on (docs/09 · The journal in a remote store)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.executors.inline import InlineExecutor
from skein.testing.stores import MemoryRoot, MemoryStore

URL = "memory://journal"
STEPS = '''from skein import Result, when


@when("one {n:int}", outputs={"n": int})
def one(ctx, n):
    """One."""
    return Result(0, outputs={"n": n + 1})
'''
FLOW = "FLOW: f\n  WHEN one 1\n    AS [a]\n  WHEN one {a.n}\n    AS [b]\n  RETURN {b.n}\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    MemoryStore.roots.pop(URL, None)
    for name, text in {
        "skein.toml": f'[store]\nurl = "{URL}"\n',
        "steps/s.py": STEPS,
        "flows/f.skein": FLOW,
    }.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    return tmp_path


def records(remote: MemoryRoot) -> list[dict[str, Any]]:
    segments = [v for k, v in sorted(remote.objects.items()) if "/journal/" in k]
    return [json.loads(line) for line in b"".join(segments).splitlines()]


class Watching(InlineExecutor):
    """Calls `act` when a job is submitted."""

    seen: list[Any]
    act: Any = None

    def submit(self, job: Any) -> Any:
        self.act(job)
        return super().submit(job)


def test_the_store_knows_a_job_before_it_starts(root: Path) -> None:
    remote, seen = MemoryStore.root(URL), []
    executor = Watching()

    def look(job: Any) -> None:
        last = records(remote)[-1]
        seen.append((last["type"], last["job_id"] == job.job_id))

    executor.act = look
    run = Skein(root).run("flows/f.skein", executor=executor)
    assert run.status == "passed", run.problems
    assert seen == [("attempt.started", True)] * 2
    assert run.dir is not None
    local = [json.loads(line) for line in (run.dir / "journal.jsonl").read_text().splitlines()]
    assert records(remote) == local and local[-1]["type"] == "run.finished"


def test_an_engine_whose_run_was_taken_stops(root: Path) -> None:
    remote = MemoryStore.root(URL)
    executor = Watching()

    def take(job: Any) -> None:
        if job.execution == 1:
            number = sum("/journal/" in key for key in remote.objects) + 1
            remote.put(f"{job.run_id}/journal/{number:08d}.jsonl", b'{"seq": 99}\n')
            remote.put(f"{job.run_id}/run.json", b"theirs")

    executor.act = take
    run = Skein(root).run("flows/f.skein", executor=executor)
    assert run.exit_status == 4 and run.failure is not None
    assert "another engine went on with run" in run.failure.message
    assert remote.get(f"{run.id}/run.json") == b"theirs"
    assert not any(key.endswith("skein.log") for key in remote.objects)
    assert run.dir is not None and "another engine" in (run.dir / "skein.log").read_text()


def test_a_journal_that_cannot_be_written_stops_the_engine(root: Path) -> None:
    remote = MemoryStore.root(URL)
    executor = Watching()

    def fail(job: Any) -> None:
        if job.execution == 1:
            remote.fail_next_put = "/journal/"

    executor.act = fail
    run = Skein(root).run("flows/f.skein", executor=executor)
    assert (run.status, run.exit_status) == ("failed", 4)
    assert run.dir is not None and run.id is not None
    assert "cannot write the journal to the store" in (run.dir / "skein.log").read_text()
    again = Skein(root).resume(run.id, executor="inline")
    assert again.status == "passed", again.problems
    assert records(remote)[-1]["type"] == "run.finished"


def test_a_resume_refuses_a_run_that_went_on_elsewhere(root: Path) -> None:
    remote = MemoryStore.root(URL)
    sk = Skein(root)
    run = sk.run("flows/f.skein", executor="inline")
    assert run.dir is not None and run.id is not None
    text = (run.dir / "journal.jsonl").read_text().splitlines(keepends=True)
    (run.dir / "journal.jsonl").write_text("".join(text[:-3]))
    before = dict(remote.objects)
    again = sk.resume(run.id, executor="inline")
    assert [p.code for p in again.problems] == ["R006"]
    assert "went on with run" in again.problems[0].message
    assert remote.objects == before
