"""`self.trace` in a whole run: what the driver saw is what the run keeps (docs/08)."""

import json
from pathlib import Path

import pytest

from skein import Skein

STEPS = """
from skein import Driver, Result, capability, otherwise, when
from skein.sdk import DriverError


class Asker(Driver):
    @capability(idempotent=True)
    def ask(self, text: str) -> None:
        trace = self.trace
        self.usage(seen=[trace.trace_id, trace.span_id, trace.traceparent])
        if text != "help":
            raise DriverError("busy", kind="rate_limit", retry_after_s=0)


@when("it asks {text}", drivers={"asker": ["ask"]})
def ask(ctx, text):
    ctx.drivers.asker.ask(text)
    return Result()


@otherwise("help is asked instead", drivers={"asker": ["ask"]})
def ask_for_help(ctx):
    ctx.drivers.asker.ask("help")
    return Result()
"""
FLOW = """FLOW: F
  SCENARIO: Main
    WHEN it asks busy
      RETRY 2 TIMES EVERY 10 ms
      OTHERWISE help is asked instead
"""


def test_every_call_of_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    for name, text in {
        "skein.toml": '[project]\nname = "p"\n\n[drivers.asker]\nuse = "steps.ask:Asker"\n',
        "steps/ask.py": STEPS,
        "flows/f.skein": FLOW,
    }.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    done = Skein(tmp_path).run("flows/f.skein")
    assert done.status == "passed", done.explain()
    records = [
        (json.loads(line), json.loads((path.parent / "job.json").read_text()))
        for path in tmp_path.rglob("calls.jsonl")
        for line in path.read_text().splitlines()
    ]
    assert sorted(record["outcome"] for record, _ in records) == ["error", "error", "ok"]
    assert len({record["span_id"] for record, _ in records}) == 3
    for record, job in records:
        _, trace, line, _ = job["traceparent"].split("-")
        span = record["span_id"]
        assert record["extra"]["seen"] == [trace, span, f"00-{trace}-{span}-01"]
        assert record["parent_span_id"] == line
