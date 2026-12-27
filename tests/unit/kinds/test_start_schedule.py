"""T20.5: the start steps of the core, `START every …` (docs/06 · Schedules)."""

from __future__ import annotations

from pathlib import Path

import pytest

from skein import Skein
from skein.api.results import PlanResult
from skein.env.config import load_config
from skein.model.plan import Literal
from tests.support.v021 import project, write


def planned(tmp_path: Path, start: str, config: str = "") -> PlanResult:
    root = project(tmp_path, "", config)
    return Skein(root).plan(write(root, f"  START {start}\n  THEN work one\n"))


def problems(result: PlanResult) -> list[str]:
    return [f"{p.code} {p.message}" for p in result.problems]


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("every 5 min", 300),
        ("every 5 minutes", 300),
        ("every 1 minute", 60),
        ("every 2 h", 7200),
        ("every 2 hours", 7200),
        ("every 90 seconds", 90),
        ("every 1 day", 86400),
        ("every 7 days", 604800),
    ],
)
def test_the_plan_has_the_interval(tmp_path: Path, text: str, seconds: int) -> None:
    result = planned(tmp_path, text)
    assert problems(result) == []
    assert result.plan is not None and result.plan.start is not None
    assert result.plan.start.step_id == "skein.builtin.start:Every"
    assert result.plan.start.params == {"interval": Literal(seconds)}


def test_the_plan_has_the_time_of_the_day(tmp_path: Path) -> None:
    result = planned(tmp_path, "every day at 07:30")
    assert problems(result) == []
    assert result.plan is not None and result.plan.start is not None
    assert result.plan.start.step_id == "skein.builtin.start:EveryDay"
    assert result.plan.start.params == {"time": Literal("07:30")}


@pytest.mark.parametrize("text", ["every day at 24:00", "every day at 7:30", "every day at noon"])
def test_a_time_that_is_none(tmp_path: Path, text: str) -> None:
    (problem,) = planned(tmp_path, text).problems
    assert problem.code == "P031" and "parameter time" in problem.message


def test_an_interval_below_a_minute(tmp_path: Path) -> None:
    (problem,) = planned(tmp_path, "every 30 s").problems
    assert (problem.code, problem.message) == (
        "P031",
        "a schedule has an interval of 1 min or more",
    )


@pytest.mark.parametrize("text", ["every 1 h", "every day at 07:30"])
def test_a_schedule_always_passes(tmp_path: Path, text: str) -> None:
    root = project(tmp_path)
    run = Skein(root).run(write(root, f"  START {text}\n  THEN work one\n"), executor="inline")
    assert run.status == "passed", run.explain()
    assert Skein(root).run(root / "flows/test.skein", dry_run=True).status == "passed"


def test_a_step_of_the_project_goes_first(tmp_path: Path) -> None:
    own = (
        "from skein import Result, start\n\n\n"
        '@start("every {n:int} h")\ndef hourly(ctx, n):\n    """Own."""\n    return Result(0)\n'
    )
    root = project(tmp_path, own)
    plan = Skein(root).plan(write(root, "  START every 2 h\n  THEN work one\n")).plan
    assert plan is not None and plan.start is not None
    assert str(plan.start.step_id).endswith(":hourly")


def test_the_time_zone_of_the_project(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text('[skein]\ntimezone = "Europe/Berlin"\n')
    assert load_config(tmp_path).timezone == "Europe/Berlin"
    (tmp_path / "skein.toml").write_text("")
    assert load_config(tmp_path).timezone == "UTC"


def test_an_unknown_time_zone(tmp_path: Path) -> None:
    for name in ('"Europe/Nowhere"', '"../../etc/passwd"', '""', "3"):
        (tmp_path / "skein.toml").write_text(f"[skein]\ntimezone = {name}\n")
        found = load_config(tmp_path).problems
        assert any("skein.timezone" in p.message for p in found), name
