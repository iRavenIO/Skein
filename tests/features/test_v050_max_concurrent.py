"""At most `max_concurrent` calls of a binding at a time (docs/08 · Calls at the same time)."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.storage.lock import RunLocked, take
from skein.worker import slots as slots_module
from skein.worker.slots import slots

DRIVERS = '''import time

from skein import Driver, capability


class Model(Driver):
    @capability()
    def ask(self, text: str) -> str:
        """Take a while, and say when it had its slot."""
        begin = time.time()
        time.sleep(0.8)
        found = self.answer(text)
        self.usage(begin=begin, end=time.time())
        return found

    @capability()
    def answer(self, text: str) -> str:
        """Answer."""
        return text.upper()
'''
STEPS = '''from skein import Result, then


@then("ask {x}", drivers={"model": ["ask", "answer"]}, outputs={"value": str})
def ask(ctx, x):
    """Ask."""
    return Result(0, outputs={"value": ctx.drivers.model.ask(x)})
'''
FEATURE = """FLOW: F
  RUN [Every]
    AS [all]

  SCENARIO OUTLINE: Every
    THEN ask {x}
    PER [x] IN {input.items}
      IN PARALLEL {6}
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for folder in ("flows", "steps", "config/drivers"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "flows/f.skein").write_text(FEATURE)
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "drivers.py").write_text(DRIVERS)
    (tmp_path / "skein.toml").write_text(
        '[skein]\nmax_parallel = 6\n[drivers.model]\nuse = "drivers:Model"\n'
    )
    return tmp_path


def limit(root: Path, value: int) -> None:
    (root / "config/drivers/model.yaml").write_text(f"max_concurrent: {value}\n")


def calls(run: Any) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for path in run.dir.rglob("calls.jsonl")
        for line in path.read_text().splitlines()
    ]


def most(records: list[dict[str, Any]]) -> int:
    """The most calls that ran at a time, by the clock of the driver. The times of a record are
    wider: they also have what it takes to get a slot and to give it back."""
    changes = []
    for record in records:
        changes += [(record["extra"]["begin"], 1), (record["extra"]["end"], -1)]
    now = found = 0
    for _, change in sorted(changes):
        now += change
        found = max(found, now)
    return found


@pytest.mark.own_executor
def test_row_106_two_calls_at_a_time(root: Path) -> None:
    limit(root, 2)
    run = Skein(root).run("flows/f.skein", {"items": list("abcdef")})
    assert run.status == "passed", run.explain()
    records = calls(run)
    assert len(records) == 6  # the call inside a call needs no slot of its own
    assert most(records) == 2
    assert [r for r in records if r["extra"].get("waited_s", 0) > 0.1]
    assert not list((root / ".runs/.slots/model").iterdir())
    assert len(list((root / ".runs").glob("*/run.json"))) == 1


def test_no_limit_without_the_setting(root: Path) -> None:
    run = Skein(root).run("flows/f.skein", {"items": list("abcdef")})
    assert most(calls(run)) > 2
    assert not (root / ".runs/.slots").exists()


def test_a_limit_below_zero_is_a_problem(root: Path) -> None:
    limit(root, -1)
    found = Skein(root).run("flows/f.skein", {"items": ["a"]})
    assert [(p.code, p.message) for p in found.problems] == [
        ("C005", "drivers.model.max_concurrent: -1 is less than 0")
    ]


HOLD = """import sys, time
from pathlib import Path
from skein.worker.slots import slots
with slots(Path(sys.argv[1]), 1)():
    print("held", flush=True)
    time.sleep(60)
"""


def test_the_slot_of_a_killed_process_is_taken_over(tmp_path: Path) -> None:
    held = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(tmp_path)], stdout=subprocess.PIPE, text=True
    )
    assert held.stdout is not None
    assert held.stdout.readline() == "held\n"
    assert (tmp_path / "1.lock").read_text() == str(held.pid)
    waits: list[float] = []

    def wait() -> None:
        with slots(tmp_path, 1)() as waited:
            waits.append(waited)
            assert (tmp_path / "1.lock").read_text() == str(os.getpid())

    waiting = threading.Thread(target=wait)
    waiting.start()
    time.sleep(0.2)
    assert not waits
    held.send_signal(signal.SIGKILL)
    held.wait()
    held.stdout.close()
    waiting.join(timeout=10)
    assert len(waits) == 1 and waits[0] > 0.1
    assert not (tmp_path / "1.lock").exists()


def test_the_wait_has_the_time_to_take_the_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a busy disk that is long. Without it a call seems to begin before it has its slot."""
    tries = []

    def slow(path: Path) -> int:
        tries.append(path)
        if len(tries) == 1:
            raise RunLocked("held")
        time.sleep(0.3)
        return take(path)

    monkeypatch.setattr(slots_module, "take", slow)
    with slots(tmp_path, 1)() as waited:
        assert waited >= 0.3


def test_threads_never_share_a_slot(tmp_path: Path) -> None:
    """Many contenders for two slots, so that a file is often opened while it goes away."""
    inside: list[int] = []
    highest: list[int] = []

    def work() -> None:
        for _ in range(5):
            with slots(tmp_path, 2)():
                inside.append(1)
                highest.append(len(inside))
                time.sleep(0.002)
                inside.pop()

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert len(highest) == 40 and max(highest) <= 2
