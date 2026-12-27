"""`ALLOW … FAILURES` and exit status 5 (docs/20 · Failed passes)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main
from skein.executors.inline import InlineExecutor

STEPS = '''from skein import Result, then


@then("work on {n:int} below {limit:int}")
def work(ctx, n, limit):
    """Work."""
    return Result.failed("too big") if n >= limit else Result(0)


@then("tidy up")
def clean(ctx):
    """Tidy."""
    return Result(0)
'''
FEATURE = """FLOW: F
  SCENARIO: Main
    RUN [Items]
      AS [all]
{route}
  SCENARIO OUTLINE: Items
    THEN work on {{n}} below {{input.limit}}
    PER [n] IN {{input.numbers}}
{sub}
  SCENARIO: Tidy
    THEN tidy up
"""
ROUTE = "      ON [failed]\n        GO to [Tidy]\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    return tmp_path


def run(root: Path, limit: int, sub: str = "", route: str = "", passes: int = 10) -> Run:
    """`passes` passes, numbered from 0; those from `limit` on fail."""
    text = FEATURE.format(sub=f"      {sub}\n" if sub else "", route=route)
    (root / "f.skein").write_text(text)
    inputs = {"numbers": list(range(passes)), "limit": limit}
    return Skein(root).run("f.skein", inputs=inputs, executor=InlineExecutor())


def data(found: Run) -> dict[str, object]:
    assert found.dir is not None
    loaded: dict[str, object] = json.loads((found.dir / "run.json").read_text())
    return loaded


def test_row_93_failures_within_the_allowance(root: Path) -> None:
    found = run(root, 8, "ALLOW {20%} FAILURES")
    assert (found.status, found.exit_status) == ("passed", 5)
    assert data(found)["failed_passes"] == 2 and data(found)["exit_status"] == 5
    assert found.outputs("all")["failed"] == 2


def test_more_failures_than_allowed(root: Path) -> None:
    found = run(root, 7, "ALLOW {20%} FAILURES")
    assert (found.status, found.exit_status) == ("failed", 1)
    assert found.failure is not None and found.failure.reason == "too_many_failures"
    assert "3 of 10 passes failed" in found.failure.message
    assert "rejected.jsonl" in found.failure.message


def test_the_failed_route_applies(root: Path) -> None:
    found = run(root, 7, "ALLOW {2} FAILURES", ROUTE)
    assert (found.status, found.exit_status) == ("passed", 5)
    assert found.path[-1] == "Tidy" and data(found)["failed_passes"] == 3


def test_every_pass_failed(root: Path) -> None:
    found = run(root, 0)
    assert (found.status, found.exit_status) == ("failed", 1)
    assert found.failure is not None and found.failure.reason == "all_passes_failed"
    assert run(root, 0, "ALLOW {100%} FAILURES").exit_status == 5


def test_some_failures_without_allow(root: Path) -> None:
    assert run(root, 1).exit_status == 5


def test_no_failure(root: Path) -> None:
    for sub in ("", "ALLOW {0} FAILURES"):
        found = run(root, 10, sub)
        assert (found.status, found.exit_status) == ("passed", 0)
        assert "failed_passes" not in data(found)
    assert run(root, 0, passes=0).exit_status == 0


def test_a_routed_stop_on_failure(root: Path) -> None:
    found = run(root, 7, "STOP ON FAILURE", ROUTE)
    assert (found.status, found.exit_status) == ("passed", 5)
    assert data(found)["failed_passes"] == 1


def test_allow_with_stop_on_failure(root: Path) -> None:
    found = run(root, 0, "ALLOW {2} FAILURES\n      STOP ON FAILURE")
    assert [p.code for p in found.problems] == ["P036"]


def test_the_summary_says_so(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run(root, 8)
    monkeypatch.chdir(root)
    text = (root / "f.skein").read_text().replace("input.numbers", "config.numbers")
    (root / "f.skein").write_text(text)
    (root / "skein.toml").write_text("[config]\nnumbers = [1, 2, 9]\n")
    assert main(["run", "f.skein", "--input", "limit=5"]) == 5
    printed = capsys.readouterr()
    assert "passed with 1 failed passes (see " in printed.out + printed.err
    assert "rejected.jsonl)" in printed.out + printed.err


@pytest.mark.parametrize("kind", ["return", "attempt.finished"])
def test_resume_counts_the_same(root: Path, kind: str) -> None:
    for sub, route, status in (("", "", 5), ("ALLOW {1} FAILURES", "", 1), ("", ROUTE, 5)):
        full = run(root, 8, sub, route)
        assert full.dir is not None and full.id is not None and full.exit_status == status
        journal = full.dir / "journal.jsonl"
        lines = journal.read_text().splitlines(keepends=True)
        last = max(i for i, line in enumerate(lines) if json.loads(line)["type"] == kind)
        journal.write_text("".join(lines[: last + 1]))
        kept = {**data(full), "status": "running", "exit_status": None}
        kept.pop("failed_passes", None)
        (full.dir / "run.json").write_text(json.dumps(kept))
        again = Skein(root).resume(full.id, executor=InlineExecutor())
        assert again.exit_status == status, again.explain()
        assert data(again).get("failed_passes") == data(full).get("failed_passes")
