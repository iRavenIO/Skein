"""What the parallel features of the tests share: steps that nap, and what overlapped."""

from datetime import datetime
from pathlib import Path
from typing import Any

from tests.support.v021 import journal, project

NAPS = '''import time
from pathlib import Path

from skein import File, Result, then


@then("nap {seconds:float} for {text}", outputs={"value": str})
def nap(ctx, seconds, text):
    """Sleep, then echo the text; a text that starts with bad fails."""
    time.sleep(seconds)
    ctx.metrics.add("naps", 1)
    if text.startswith("bad"):
        return Result.fail(f"bad text {text}")
    return Result(0, outputs={"value": text})


@then("count {text} in {log}", outputs={"value": str})
def count(ctx, text, log):
    """Append the text to a file: once per run of the step."""
    with Path(log).open("a") as stream:
        stream.write(text + "\\n")
    time.sleep(0.3)
    return Result(0, outputs={"value": text})
'''


def nap_project(tmp_path: Path, config: str = "") -> Path:
    return project(tmp_path, NAPS, config)


def spans(run: Any) -> dict[str, tuple[float, float]]:
    """The start and end of every job, from the journal."""
    started: dict[str, float] = {}
    found = {}
    for record in journal(run):
        at = datetime.fromisoformat(record["ts"]).timestamp()
        if record["type"] == "attempt.started":
            started.setdefault(record["job_id"], at)
        elif record["type"] == "attempt.finished":
            found[record["job_id"]] = started[record["job_id"]], at
    return found


def overlap(run: Any) -> int:
    """The most jobs that ran at the same time."""
    events = sorted(
        event for start, end in spans(run).values() for event in ((start, 1), (end, -1))
    )
    now = most = 0
    for _, change in events:
        now += change
        most = max(most, now)
    return most
