"""The stop check of the run loop (T14.2, docs/21)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from skein import Skein
from skein.engine.branches import Branch
from skein.engine.controls import ran_lines, stops
from skein.model.controls import NO_CONTROLS, Stop
from skein.model.plan import Plan
from skein.model.result import FrameRequest, Outcome, Result
from tests.support.v021 import project, write

BODY = (
    "  THEN work {input.a}\n    AS [one]\n"  # line 2
    "  RUN [Inner]\n"  # line 4
    "  GO to [Inner]\n"  # line 5
    "\n  SCENARIO: Inner\n"
    "    THEN work {input.a}\n"  # line 8
)


def planned(tmp_path: Path) -> Plan:
    root = project(tmp_path)
    result = Skein(root).plan(write(root, BODY), {"a": "x"})
    assert result.plan is not None
    return result.plan


def runtime(plan: Plan, stop: Stop | None, ran: set[int] | None = None) -> Any:
    return SimpleNamespace(
        plan=plan,
        stop=stop,
        stop_skip=False,
        stopped=None,
        ran=set(ran or ()),
        outline=lambda name: None,
    )


def line(plan: Plan, number: int) -> Any:
    return next(b for b in plan.lines if b.line.location.line == number)


def state() -> Any:
    return SimpleNamespace(stack=[], branch=Branch("root", []))


OK = Outcome.ok(Result(0))
FRAME: Any = None


def test_stop_values_and_controls() -> None:
    assert Stop.to(4).controls() == {"to": 4, "pause": False}
    assert Stop.pause().controls() == {"to": None, "pause": True}
    assert Stop.pause(6).controls() == {"to": 6, "pause": True}
    assert NO_CONTROLS == {"to": None, "pause": False}


def test_a_to_stop_matches_its_line_once(tmp_path: Path) -> None:
    plan = planned(tmp_path)
    rt = runtime(plan, Stop.to(2))
    assert stops((line(plan, 8), OK, FRAME), state(), rt) is False
    assert stops((line(plan, 2), OK, FRAME), state(), rt) is True
    assert rt.stopped == {"line": 2, "key": "one", "by": "to"}
    # The same line running again in the same run does not stop again.
    assert stops((line(plan, 2), OK, FRAME), state(), rt) is False


def test_a_line_that_ran_before_a_resume_does_not_stop(tmp_path: Path) -> None:
    plan = planned(tmp_path)
    rt = runtime(plan, Stop.to(2), ran={2})
    assert stops((line(plan, 2), OK, FRAME), state(), rt) is False


def test_a_run_line_that_starts_its_call_has_not_run(tmp_path: Path) -> None:
    plan = planned(tmp_path)
    rt = runtime(plan, Stop.to(4))
    starting = Outcome.ok(Result(0), FrameRequest("call", "Inner"))
    assert stops((line(plan, 4), starting, FRAME), state(), rt) is False
    assert stops((line(plan, 4), OK, FRAME), state(), rt) is True


def test_pause_stops_at_every_executed_line_but_not_at_go(tmp_path: Path) -> None:
    plan = planned(tmp_path)
    rt = runtime(plan, Stop.pause())
    jump = Outcome.ok(Result(0), FrameRequest("jump", "Inner"))
    assert stops((line(plan, 5), jump, FRAME), state(), rt) is False
    assert stops((line(plan, 8), OK, FRAME), state(), rt) is True
    assert rt.stopped == {"line": 8, "key": "inner.work", "by": "pause"}


def test_the_skipped_decision_is_the_first_one_after_resume(tmp_path: Path) -> None:
    plan = planned(tmp_path)
    rt = runtime(plan, Stop.pause())
    rt.stop_skip = True
    assert stops((line(plan, 2), OK, FRAME), state(), rt) is False
    assert stops((line(plan, 8), OK, FRAME), state(), rt) is True


def test_ran_lines_leave_out_the_open_execution() -> None:
    records: list[dict[str, Any]] = [
        {"type": "run.started"},
        {"type": "line.started", "line": 2, "execution": 1},
        {"type": "commit"},
        {"type": "line.started", "line": 4, "execution": 2},
    ]
    assert ran_lines(records, 2) == {2}
    assert ran_lines(records, None) == {2, 4}
