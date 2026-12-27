"""Driver calls in a run: records, metrics, `show` and `--strict` (docs/08 · Call records)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from tests.support import recording

STEPS = '''from skein import Result, then
from skein.sdk import DriverError


@then("ask {text}", drivers={"asker": ["ask"]}, outputs={"answer": str})
def ask(ctx, text):
    """Ask, and go on when the driver fails."""
    try:
        return Result(0, outputs={"answer": ctx.drivers.asker.ask(text)})
    except DriverError:
        return Result(0, outputs={"answer": "none"})


@then("must ask {text}", drivers={"asker": ["ask"]})
def must(ctx, text):
    """Ask."""
    ctx.drivers.asker.ask(text)
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "askers.py").write_text(Path(recording.__file__).read_text())
    (tmp_path / "skein.toml").write_text('[drivers.asker]\nuse = "askers:LiveAsker"\n')
    (tmp_path / "f.skein").write_text(
        "FLOW: F\n  THEN ask hi\n    AS [a]\n  THEN ask please fail\n    AS [b]\n"
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_row_98_records_and_totals(root: Path) -> None:
    run = Skein(root).run("f.skein")
    assert run.status == "passed" and run.exit_status == 0 and run.dir is not None
    data = json.loads((run.dir / "run.json").read_text())
    assert data["metrics"] == {
        "driver_calls": 2,
        "driver_errors.refusal": 1,
        "driver_error_lines": 1,
        "input_tokens": 20,
        "output_tokens": 4,
    }
    files = sorted(run.dir.glob("steps/*/attempt-1/calls.jsonl"))
    assert len(files) == 2
    spans = set()
    for file in files:
        job = json.loads((file.parent / "job.json").read_text())
        version, trace, span, flags = job["traceparent"].split("-")
        assert (version, trace, flags) == ("00", data["trace_id"], "01")
        assert [r["parent_span_id"] for r in lines(file)] == [span]
        spans.add(span)
    assert len(spans) == 2
    assert len({r["trace_id"] for r in [data]}) == 1


def test_show(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "f.skein"]) == 0
    assert "with driver errors: 1 line(s) that passed" in capsys.readouterr().out
    assert main(["show", "last"]) == 0
    text = capsys.readouterr().out
    assert "passed (with driver errors)" in text and "refusal 1" in text
    assert "10 in, 2 out" in text
    assert "driver calls: 2 calls · errors: refusal 1 · 0 retries · tokens: 20 in, 4 out" in text
    assert main(["show", "last", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["totals"] == {
        "calls": 2,
        "errors": {"refusal": 1},
        "retries": 0,
        "input_tokens": 20,
        "output_tokens": 4,
    }
    first, second = data["executions"]
    assert first["usage"]["calls"] == 1 and first["driver_errors"] is False
    assert second["usage"]["errors"] == {"refusal": 1} and second["driver_errors"] is True
    assert main(["show", "last", "4"]) == 0
    assert "call asker.ask · " in capsys.readouterr().out


def test_strict(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "f.skein", "--strict"]) == 5
    assert Skein(root).run("f.skein", strict=True).exit_status == 5
    (root / "f.skein").write_text("FLOW: F\n  THEN ask hi\n    AS [a]\n")
    assert main(["run", "f.skein", "--strict"]) == 0
    (root / "f.skein").write_text("FLOW: F\n  THEN must ask fail\n")
    run = Skein(root).run("f.skein", strict=True)
    assert run.exit_status == 1 and run.dir is not None
    metrics = json.loads((run.dir / "run.json").read_text())["metrics"]
    assert "driver_error_lines" not in metrics
    assert metrics["driver_errors.refusal"] == metrics["driver_calls"]


def test_a_paused_strict_run_stays_strict(root: Path) -> None:
    sk = Skein(root)
    paused = sk.run("f.skein", strict=True, stop=Stop.to(2))
    assert paused.status == "paused" and paused.id is not None and paused.dir is not None
    trace = json.loads((paused.dir / "run.json").read_text())["trace_id"]
    done = sk.resume(paused.id)
    assert done.status == "passed" and done.exit_status == 5
    assert json.loads((paused.dir / "run.json").read_text())["trace_id"] == trace


def test_the_calls_of_an_outline_and_a_dropped_setting(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Each one]\n      AS [all]\n\n"
        "  SCENARIO OUTLINE: Each one\n    THEN ask {x}\n    PER [x] IN {input.items}\n"
    )
    run = Skein(root).run("f.skein", inputs={"items": ["drop a", "b", "fail c"]})
    assert run.status == "passed", run.explain()
    assert main(["show", "last", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    outline, first = data["executions"]
    assert outline["usage"]["calls"] == 3 and outline["usage"]["input_tokens"] == 30
    assert first["usage"]["calls"] == 1 and first["dropped"] == ["temperature"]
    assert main(["show", "last"]) == 0
    assert "settings not accepted: temperature" in capsys.readouterr().out
