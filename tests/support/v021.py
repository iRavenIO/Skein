"""Stage 13 test support: a small project whose steps need no drivers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from skein import Skein

STEPS = '''import hashlib

from skein import Result, File, Rows, then, start, given, when
from pathlib import Path
from skein.rows import read


@start("begin {text}", outputs={"value": str})
def begin(ctx, text):
    """Start the run."""
    return Result(0, outputs={"value": text})


@then("work {text}", outputs={"value": str})
def work(ctx, text):
    """Echo a text; a text that starts with bad fails."""
    ctx.metrics.add("work", 1)
    if str(text).startswith("bad"):
        return Result.fail(f"bad text {text}")
    return Result(0, outputs={"value": str(text)})


@given("a flag {value:int}", outputs={"valid": bool, "level": str}, codes={2: "poor", 3: "good"})
def flag(ctx, value):
    """Return a flag and a level."""
    return Result(0, outputs={"valid": bool(value), "level": "poor" if not value else "good"})


@when("the code is {n:int}", outputs={"n": int}, codes={2: "two", 3: "three"})
def code_of(ctx, n):
    """Return the code n."""
    return Result(n, outputs={"n": n})


@then("write {text} to a file", outputs={"file": File})
def write_file(ctx, text):
    """Write a text into the work folder."""
    path = Path(ctx.workdir) / "out.txt"
    path.write_text(str(text))
    return Result(0, outputs={"file": File(path)})


@then("triage {issue} for {company}", outputs={"value": str})
def triage(ctx, issue, company):
    """Join the two fields of a ticket."""
    return Result(0, outputs={"value": f"{company}:{issue}"})


@then("show the row {row:json}", outputs={"row": dict})
def show_row(ctx, row):
    """Return the row it was given."""
    return Result(0, outputs={"row": row})


@then("show the slice {part:slice}", outputs={"start": int, "stop": int, "rows": list})
def show_slice(ctx, part):
    """Read the rows of a slice."""
    rows = read(part.rows, part.start, part.stop)
    return Result(0, outputs={"start": part.start, "stop": part.stop, "rows": rows})


@then("rate {text}", outputs={"level": "required|in:low,high|convert"})
def rate(ctx, text):
    """Rate a text; the answer must be low or high."""
    return Result(0, outputs={"level": str(text)})


@then("note the call in {target}", cache=True, outputs={"calls": int})
def note_the_call(ctx, target):
    """Append a line to a file and say how many lines it has; cached."""
    path = Path(target)
    with path.open("a") as stream:
        stream.write("call" + chr(10))
    return Result(0, outputs={"calls": len(path.read_text().splitlines())})


@then("take the table", outputs={"count": int, "first": dict})
def take_table(ctx, table):
    """Count the rows of a data table."""
    return Result(0, outputs={"count": len(table), "first": table[0] if table else {}})
'''


def project(tmp_path: Path, extra_steps: str = "", config: str = "") -> Path:
    """A project with the steps above (and `extra_steps`) and an empty configuration."""
    (tmp_path / "steps").mkdir(parents=True, exist_ok=True)
    (tmp_path / "skein.toml").write_text(config)
    (tmp_path / "steps/steps.py").write_text(STEPS)
    if extra_steps:
        (tmp_path / "steps/extra.py").write_text(extra_steps)
    (tmp_path / "features").mkdir(exist_ok=True)
    return tmp_path


def write(root: Path, body: str, name: str = "test.feature") -> Path:
    path = root / "features" / name
    path.write_text("FEATURE: Test\n" + body)
    return path


def journal(run: Any) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (run.dir / "journal.jsonl").read_text().splitlines()]


def log(run: Any, root: Path) -> list[dict[str, Any]]:
    folder = next((root / "logs").rglob("*.jsonl"), None) if (root / "logs").exists() else None
    return [json.loads(x) for x in folder.read_text().splitlines()] if folder else []


def skein(root: Path, **options: Any) -> Skein:
    return Skein(root, **options)
