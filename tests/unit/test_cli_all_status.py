"""The exit status of `skein run --all` (docs/11 · Exit statuses)."""

from pathlib import Path

import pytest

from skein.cli import main
from skein.cli.common import most_severe

STEPS = '''from skein import Result, given


@given("check {n:int}")
def check(ctx, n):
    """Check."""
    return Result.failed("bad") if n == 2 else Result(0)

'''


def test_the_order() -> None:
    statuses = [0, 5, 3, 1, 2, 4]
    for i, low in enumerate(statuses):
        for high in statuses[i:]:
            assert most_severe(low, high) == most_severe(high, low) == high


@pytest.mark.parametrize(("third", "status"), [("GIVEN check 1", 5), ("GIVEN check 2", 1)])
def test_run_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, third: str, status: int) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    folder = tmp_path / "flows"
    folder.mkdir()
    (folder / "a.skein").write_text("FLOW: A\n  GIVEN check 1\n")
    (folder / "b.skein").write_text(
        "FLOW: B\n  SCENARIO: Main\n    RUN [Work]\n\n  SCENARIO OUTLINE: Work\n"
        "    GIVEN check {n}\n    PER [n] IN {config.numbers}\n"
    )
    (folder / "c.skein").write_text(f"FLOW: C\n  {third}\n")
    (tmp_path / "skein.toml").write_text("[config]\nnumbers = [1, 2]\n")
    monkeypatch.chdir(tmp_path)
    assert main(["run", "flows", "--all"]) == status
