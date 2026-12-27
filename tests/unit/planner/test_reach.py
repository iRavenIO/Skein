from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.planner.reach import reachable_lines

STEP = '''from skein import Result, then


@then("work", codes={10: "odd"})
def work(ctx):
    """Work."""
    return Result(0)
'''

STRAIGHT = "FLOW: F\n  THEN work\n    AS [a]\n  THEN work\n    AS [b]\n  THEN work\n    AS [c]\n"

ROUTED = """\
FLOW: F
  BACKGROUND:
    ON [failed]
      GO to [Report]

  SCENARIO: Main
    THEN work
      AS [a]
      ON [odd]
        GO to [Odd]
    RUN [Child]
      AS [child]
    THEN work
      AS [b]

  SCENARIO: Odd
    THEN work
      AS [c]

  SCENARIO: Child
    THEN work
      AS [d]

  SCENARIO: Report
    THEN work
      AS [e]

  SCENARIO: Unused
    THEN work
      AS [f]
"""

MAIN, CALL, AFTER, ODD, CHILD, REPORT = 7, 11, 13, 17, 21, 25


def reach(tmp_path: Path, text: str, **limits: Any) -> set[int]:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEP)
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "f.skein").write_text(text)
    plan = Skein(tmp_path).plan("f.skein").plan
    assert plan is not None
    return reachable_lines(plan, **limits)


@pytest.mark.parametrize(
    ("limits", "lines"),
    [
        ({}, {2, 4, 6}),
        ({"stop": 4}, {2, 4}),
        ({"start_lines": [4]}, {4, 6}),
        ({"start_lines": [4], "stop": 4}, {4}),
        ({"start_lines": [4, 6], "stop": 4}, {4, 6}),
        ({"start_lines": [99]}, {2, 4, 6}),  # unsure: everything
    ],
)
def test_a_straight_root(tmp_path: Path, limits: dict[str, int], lines: set[int]) -> None:
    assert reach(tmp_path, STRAIGHT, **limits) == lines


def test_routes_calls_and_the_handler_count(tmp_path: Path) -> None:
    assert reach(tmp_path, ROUTED) == {MAIN, CALL, AFTER, ODD, CHILD, REPORT}


def test_a_stop_before_a_route_cuts_it(tmp_path: Path) -> None:
    assert reach(tmp_path, ROUTED, stop=MAIN) == {MAIN}


def test_a_stop_on_a_call_runs_the_called_scenario(tmp_path: Path) -> None:
    reached = reach(tmp_path, ROUTED, stop=CALL)
    assert {MAIN, CALL, CHILD} <= reached and AFTER not in reached


def test_from_a_line_of_a_called_scenario_its_caller_goes_on(tmp_path: Path) -> None:
    assert reach(tmp_path, ROUTED, start_lines=[CHILD]) >= {CHILD, AFTER, REPORT}
