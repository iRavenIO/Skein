import io
from pathlib import Path

import pytest

from skein import Skein
from skein.env.masking import Masker
from skein.storage.logs import Console, core_logger, summary_lines
from skein.storage.store import DirectoryStore

PLACEHOLDER = "changeme-placeholder-value"


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_step_lines_are_prefixed_and_masked() -> None:
    stream = io.StringIO()
    console = Console(stream, Masker([PLACEHOLDER]).mask)
    console.step_lines("classify", ["first", f"token {PLACEHOLDER}"])
    console.engine(f"line 3: Then use {PLACEHOLDER}")
    assert stream.getvalue().splitlines() == [
        "classify | first",
        "classify | token ***",
        "line 3: Then use ***",
    ]


def test_colour_only_on_a_terminal_without_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NO_COLOR", "CI", "TERM"):  # a CI job sets some of them
        monkeypatch.delenv(name, raising=False)
    assert not Console(io.StringIO()).color
    terminal = Terminal()
    console = Console(terminal)
    assert console.color
    console.engine("jump")
    assert "\033[" in terminal.getvalue()
    monkeypatch.setenv("NO_COLOR", "1")
    assert not Console(Terminal()).color


def test_summary_content() -> None:
    lines = summary_lines(
        "failed",
        1,
        ["Main", "Report"],
        4,
        2,
        {"tokens": 120, "cost": 0.5},
        ".runs/r1",
        ["an output was masked"],
    )
    assert lines == [
        "Run failed (exit status 1)",
        "  path: Main > Report",
        "  executions: 4, retries: 2",
        "  metrics: cost 0.5, tokens 120",
        "  folder: .runs/r1",
        "  warning: an output was masked",
    ]


def test_the_core_log_is_masked_and_respects_its_level(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path)
    logger = core_logger(store, "skein.log", "warning", Masker([PLACEHOLDER]).mask)
    logger.info("hidden")
    logger.error(f"failed with {PLACEHOLDER}")
    text = (tmp_path / "skein.log").read_text()
    assert "hidden" not in text and "ERROR failed with ***" in text


STEPS = '''from skein import Result, then


@then("count {n:int}", outputs={"n": int}, env=["API_TOKEN:secret"])
def count(ctx, n):
    """Count, and log the token."""
    ctx.log.info("using %s", ctx.env["API_TOKEN"])
    return Result(0, outputs={"n": n}, metrics={"tokens": 3})
'''


def test_a_run_prints_engine_messages_step_logs_and_a_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("API_TOKEN", PLACEHOLDER)
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/count.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    feature = tmp_path / "test.skein"
    feature.write_text("FLOW: T\n  SCENARIO: Main\n    THEN count 2\n")
    stream = io.StringIO()
    run = Skein(tmp_path).run(feature, executor="inline", console=Console(stream))
    assert run.status == "passed"
    out = stream.getvalue()
    assert PLACEHOLDER not in out
    assert "line 3: THEN count 2" in out
    assert "count | " in out and "using ***" in out
    assert "Run passed (exit status 0)" in out
    assert "executions: 1, retries: 0" in out and "metrics: tokens 3" in out
    assert run.dir is not None
    assert "using ***" in (run.dir / "steps/0001-count/attempt-1/step.log").read_text()
