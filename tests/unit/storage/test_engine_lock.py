"""One engine per run in a remote store (docs/09 · The journal in a remote store)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.executors.inline import InlineExecutor
from skein.storage.engine_lock import EngineLock
from skein.storage.journal import JournalError, JournalTaken
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock, RunLocked
from skein.storage.mirror import MirroredStore
from skein.testing.stores import MemoryRoot, MemoryStore

RUN = "20261223-101112-abcd"
KEY = f"{RUN}/engine.lock"


class Clock:
    def __init__(self) -> None:
        self.time = datetime(2026, 12, 23, tzinfo=UTC)
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.time

    def go(self, seconds: float) -> None:
        self.time += timedelta(seconds=seconds)

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.go(seconds)


@pytest.fixture
def remote() -> MemoryRoot:
    return MemoryRoot("memory://test")


@pytest.fixture
def clock() -> Clock:
    return Clock()


def lock(remote: MemoryRoot, clock: Clock, engine: str) -> EngineLock:
    return EngineLock(remote, RUN, engine, clock, clock.sleep)


def test_the_lock_names_the_engine_and_the_time(remote: MemoryRoot, clock: Clock) -> None:
    one = lock(remote, clock, "one")
    one.acquire()
    assert json.loads(remote.get(KEY)) == {"engine": "one", "renewed": "2026-12-23T00:00:00+00:00"}
    one.release()
    assert remote.objects == {}
    one.release()


def test_a_second_engine_is_refused(remote: MemoryRoot, clock: Clock) -> None:
    lock(remote, clock, "one").acquire()
    clock.go(59)
    two = lock(remote, clock, "two")
    with pytest.raises(RunLocked, match="locked by engine one, which renewed its lock 59 s ago"):
        two.acquire()
    two.release()
    assert json.loads(remote.get(KEY))["engine"] == "one"


def test_a_stale_lock_is_taken_over(remote: MemoryRoot, clock: Clock) -> None:
    one, two = lock(remote, clock, "one"), lock(remote, clock, "two")
    one.acquire()
    clock.go(60)
    two.acquire()
    assert json.loads(remote.get(KEY))["engine"] == "two"
    with pytest.raises(JournalTaken, match="engine two has the lock"):
        one.renew()
    one.release()
    assert json.loads(remote.get(KEY))["engine"] == "two"


def test_only_one_engine_wins_a_stale_lock(
    remote: MemoryRoot, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock(remote, clock, "one").acquire()
    clock.go(100)
    delete = remote.delete

    def late(key: str) -> None:
        delete(key)
        monkeypatch.undo()
        lock(remote, clock, "fast").acquire()

    monkeypatch.setattr(remote, "delete", late)
    with pytest.raises(RunLocked, match="was just taken by engine fast"):
        lock(remote, clock, "slow").acquire()
    assert json.loads(remote.get(KEY))["engine"] == "fast"


@pytest.mark.parametrize("text", [b"", b"{}", b"[1]", b'{"engine": "x", "renewed": "soon"}'])
def test_a_lock_that_no_engine_wrote_is_replaced(
    remote: MemoryRoot, clock: Clock, text: bytes
) -> None:
    remote.put(KEY, text)
    lock(remote, clock, "one").acquire()
    assert json.loads(remote.get(KEY))["engine"] == "one"


def test_a_lock_is_renewed_every_ten_seconds(remote: MemoryRoot, clock: Clock) -> None:
    one = lock(remote, clock, "one")
    one.acquire()
    seen = set()
    for _ in range(25):
        one.renew()
        seen.add(json.loads(remote.get(KEY))["renewed"][-14:-6])
        clock.go(1)
    assert seen == {"00:00:00", "00:00:10", "00:00:20"}


def test_a_renewal_that_fails_is_a_journal_error(remote: MemoryRoot, clock: Clock) -> None:
    one = lock(remote, clock, "one")
    one.acquire()
    clock.go(11)
    remote.fail_next_put = True
    with pytest.raises(JournalError, match="cannot renew the lock"):
        one.renew()


def test_a_store_without_conditions_is_read_back(remote: MemoryRoot, clock: Clock) -> None:
    remote.conditional = False
    one, two = lock(remote, clock, "one"), lock(remote, clock, "two")
    one.acquire()
    assert clock.slept == [1.0] and not one.guaranteed
    with pytest.raises(RunLocked, match="locked by engine one"):
        two.acquire()
    clock.go(100)
    remote.objects.clear()

    def other(seconds: float) -> None:
        lock(remote, clock, "late")._put(first=False)

    two.sleep = other
    with pytest.raises(RunLocked, match="locked by engine late"):
        two.acquire()


def test_the_lock_of_a_run_is_a_file_and_an_object(tmp_path: Path, remote: MemoryRoot) -> None:
    here = MirroredStore(tmp_path / "a" / RUN, remote, "memory://test")
    there = MirroredStore(tmp_path / "b" / RUN, remote, "memory://test")
    with RunLock(RunLayout(RUN, here)):
        assert (tmp_path / "a" / RUN / "lock").exists() and KEY in remote.objects
        with pytest.raises(RunLocked, match="locked by process"):
            RunLock(RunLayout(RUN, here)).acquire()
        with pytest.raises(RunLocked, match="locked by engine"):
            RunLock(RunLayout(RUN, there)).acquire()
        assert not (tmp_path / "b" / RUN / "lock").exists()
    assert remote.objects == {} and not (tmp_path / "a" / RUN / "lock").exists()


URL = "memory://locks"
STEP = '''from skein import Result, when


@when("work")
def work(ctx):
    """Work."""
    return Result(0)
'''


@pytest.fixture
def project(tmp_path: Path) -> Path:
    MemoryStore.roots.pop(URL, None)
    for name, text in {
        "skein.toml": f'[store]\nurl = "{URL}"\n',
        "steps/s.py": STEP,
        "flows/f.skein": "FLOW: f\n  WHEN work\n  WHEN work\n    AS [again]\n",
    }.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    return tmp_path


class Slow(InlineExecutor):
    """Each job takes two minutes of the clock; the engine asks for it in turns."""

    clock: Clock

    def __init__(self) -> None:
        super().__init__()
        self.turns: list[float | None] = []
        self.left = 0.0
        self.ages: list[float] = []

    def submit(self, job: Any) -> Any:
        self.left = 120.0
        return super().submit(job)

    def wait_any(self, handles: Any, timeout_s: float | None = None) -> Any:
        self.turns.append(timeout_s)
        assert timeout_s is not None
        root = MemoryStore.root(URL)
        held = next(json.loads(v) for k, v in root.objects.items() if k.endswith("engine.lock"))
        self.ages.append((self.clock() - datetime.fromisoformat(held["renewed"])).total_seconds())
        if self.left > 0:
            self.left -= timeout_s
            self.clock.go(timeout_s)
            return None
        return super().wait_any(handles, None)


def use(clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "skein.storage.lock.EngineLock", lambda *a: EngineLock(a[0], a[1], now=clock)
    )
    waits = SimpleNamespace(monotonic=lambda: clock().timestamp())
    monkeypatch.setattr("skein.engine.branches.time", waits)


def test_the_lock_is_renewed_while_a_long_job_runs(
    project: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(clock, monkeypatch)
    executor = Slow()
    executor.clock = clock
    run = Skein(project).run("flows/f.skein", executor=executor)
    assert run.status == "passed", run.problems or run.failure
    assert max(turn or 99 for turn in executor.turns) <= 5
    assert len(executor.turns) > 40 and max(executor.ages) <= 15
    assert not any(key.endswith("engine.lock") for key in MemoryStore.root(URL).objects)


def test_an_engine_that_lost_its_lock_stops(
    project: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(clock, monkeypatch)
    executor = Slow()
    executor.clock = clock
    submit = executor.submit

    def stolen(job: Any) -> Any:
        MemoryStore.root(URL).put(
            f"{job.run_id}/engine.lock",
            json.dumps({"engine": "thief", "renewed": clock().isoformat()}).encode(),
        )
        return submit(job)

    monkeypatch.setattr(executor, "submit", stolen)
    run = Skein(project).run("flows/f.skein", executor=executor)
    assert run.exit_status == 4 and run.failure is not None
    assert "engine thief has the lock" in run.failure.message
    root = MemoryStore.root(URL)
    assert json.loads(root.get(f"{run.id}/engine.lock"))["engine"] == "thief"


def test_a_store_without_conditions_gives_one_warning(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from skein.cli import main

    monkeypatch.setattr("skein.storage.engine_lock.SETTLE_S", 0)
    MemoryStore.root(URL).conditional = False
    monkeypatch.chdir(project)
    assert main(["run", "flows/f.skein"]) == 0
    printed = capsys.readouterr()
    assert (printed.out + printed.err).count("cannot guarantee that only one engine") == 1


def test_a_lock_that_cannot_be_written_stops_before_the_run(project: Path) -> None:
    MemoryStore.root(URL).fail_next_put = "engine.lock"
    run = Skein(project).run("flows/f.skein", executor="inline")
    assert run.exit_status == 4 and run.failure is not None
    assert "cannot take the lock of the run in the store" in run.failure.message
    assert MemoryStore.root(URL).objects == {}
