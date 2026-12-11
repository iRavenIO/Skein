from pathlib import Path
from typing import Any, cast

import pytest

from skein import Skein
from skein.engine import decide
from skein.engine.frames import End, Jump, Next, RunState
from skein.engine.runtime import EngineRuntime
from skein.model.context import RunContext
from skein.model.definitions import StepDef
from skein.model.feature import Condition
from skein.model.result import Failure, FrameRequest, Outcome, Result
from skein.sdk.routes import matches, problem

STEP = StepDef(
    "s:step",
    "Then",
    "step",
    "step",
    outputs={"total": "int", "risk": "str", "ok": "bool", "files": "list[str]", "ratio": "float"},
    codes={2: "high_risk"},
)
RESULT = Result(
    2, outputs={"total": 55, "risk": "high", "ok": True, "files": ["a.py"], "ratio": 0.5}
)


def compare(name: str, op: str, value: Any) -> Condition:
    return Condition("compare", name, op, value)


STEP_WITH_FLAGS = StepDef(
    "s:flags",
    "Then",
    "task",
    "flags",
    outputs={"valid": "bool", "poor": "bool", "level": "str"},
    codes={2: "high_risk", 3: "poor"},
)


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (Condition("code", "2"), True),
        (Condition("code", "0"), False),
        (Condition("true", "high_risk"), True),
        (Condition("true", "other"), False),
        (compare("risk", "=", "high"), True),
        (compare("risk", "!=", "high"), False),
        (compare("total", "=", 55), True),
        (compare("ok", "=", True), True),
        (compare("ok", "!=", False), True),
        (compare("total", "<", 60), True),
        (compare("total", "<=", 55), True),
        (compare("total", ">", 55), False),
        (compare("total", ">=", 55), True),
        (compare("ratio", "<", 1), True),
        (compare("risk", "contains", "ig"), True),
        (compare("files", "contains", "a.py"), True),
        (compare("files", "contains", "b.py"), False),
        (compare("missing", "=", "x"), False),
        (Condition("failed"), False),
    ],
)
def test_each_operator(condition: Any, expected: bool) -> None:
    assert matches(condition, RESULT, STEP) is expected


@pytest.mark.parametrize(
    ("condition", "outputs", "code", "expected"),
    [
        (Condition("true", "valid"), {"valid": True}, 0, True),
        (Condition("true", "valid"), {"valid": False}, 0, False),
        (Condition("false", "valid"), {"valid": False}, 0, True),
        (Condition("false", "valid"), {"valid": True}, 0, False),
        (Condition("false", "valid"), {}, 0, False),
        (Condition("true", "high_risk"), {}, 2, True),
        (Condition("true", "high_risk"), {}, 0, False),
        (Condition("false", "high_risk"), {}, 0, False),
    ],
)
def test_bool_outputs_and_code_names(
    condition: Condition, outputs: dict[str, Any], code: int, expected: bool
) -> None:
    result = Result(code, outputs=outputs)
    assert matches(condition, result, STEP_WITH_FLAGS) is expected


def test_plan_time_problems() -> None:
    assert problem(Condition("code", "3"), STEP) is not None
    assert problem(Condition("true", "nope"), STEP) is not None
    assert problem(Condition("false", "high_risk"), STEP) is not None
    assert problem(compare("nope", "=", 1), STEP) is not None
    assert problem(compare("risk", "<", 1), STEP) is not None
    assert problem(compare("total", "contains", 1), STEP) is not None
    assert problem(compare("total", "=", "x"), STEP) is not None
    assert problem(compare("total", "<", 60), STEP) is None
    assert problem(Condition("code", "0"), STEP) is None
    assert problem(Condition("true", "high_risk"), STEP) is None
    assert problem(Condition("true", "ok"), STEP) is None
    assert problem(Condition("false", "ok"), STEP) is None
    assert problem(Condition("failed"), STEP) is None


def test_a_name_that_is_a_bool_output_and_a_code_is_a_problem() -> None:
    step = StepDef("s:both", "Then", "task", "both", outputs={"poor": "bool"}, codes={2: "poor"})
    message = problem(Condition("true", "poor"), step)
    assert message is not None and "both" in message
    assert problem(Condition("false", "poor"), step) is None


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/work.py").write_text(
        "from skein import Result, then\n"
        '@then("measure {n:int}", outputs={"total": int}, codes={2: "big"})\n'
        "def measure(ctx, n):\n"
        '    """Measure."""\n'
        '    return Result(2 if n > 10 else 0, outputs={"total": n})\n'
        '@then("note {text}")\n'
        'def note(ctx, text):\n    """Note."""\n'
    )
    return Skein(tmp_path)


ROUTED = """FEATURE: Routes
  SCENARIO: Main
    THEN measure {input.n}
      ON [big]
        GO to [Big]
      ON [total < 5]
        GO to [Small]
      ON [total < 8]
        GO to [Medium]
    THEN note main
  SCENARIO: Big
    THEN note big
      AS [note_big]
  SCENARIO: Small
    THEN note small
      AS [note_small]
  SCENARIO: Medium
    THEN note medium
      AS [note_medium]
    GO to [Big]
"""


def run(project: Skein, n: int) -> Any:
    path = Path(project.root) / "routes.feature"
    path.write_text(ROUTED)
    return project.run(path, {"n": n}, executor="inline")


def test_first_matching_route_wins(project: Skein) -> None:
    small = run(project, 3)
    assert small.status == "passed", small.explain()
    assert small.path == ("Main", "Small")
    medium = run(project, 6)
    assert medium.path == ("Main", "Medium", "Big")
    assert run(project, 20).path == ("Main", "Big")
    plain = run(project, 9)
    assert plain.path == ("Main",) and "note" in plain.context.outputs


def test_routes_on_unknown_codes_or_outputs_are_plan_problems(project: Skein) -> None:
    path = Path(project.root) / "bad.feature"
    path.write_text(
        "FEATURE: Bad\n  SCENARIO: Main\n    THEN measure 1\n"
        "      ON [huge]\n        GO to [Other]\n      ON [size > 1]\n        GO to [Other]\n"
        "    GO to [Other]\n      ON [0]\n        GO to [Other]\n"
        "  SCENARIO: Other\n    THEN note x\n"
    )
    codes = [p.code for p in project.plan(path).problems]
    # The third route, under a GO line, is a misplaced sub-line now (S034; docs/20 · Sub-lines).
    assert sorted(codes) == ["P026", "P026", "S034"]


def test_decide_maps_requests_and_failures(project: Skein) -> None:
    path = Path(project.root) / "routes.feature"
    path.write_text(ROUTED)
    planned = project.plan(path, {"n": 1})
    assert planned.plan is not None
    line = planned.plan.lines[0]
    state = RunState([], RunContext("r"))
    frame: Any = type("F", (), {"called": False})()
    no_runtime = cast(EngineRuntime, None)
    assert decide.next(
        line, Outcome.ok(Result(0), FrameRequest("jump", "Big")), frame, state, no_runtime
    ) == Jump("Big")
    assert decide.next(line, Outcome.ok(cast(Result, None)), frame, state, no_runtime) == Next()
    failure = Failure("failed", "no")
    rt: Any = type("R", (), {"plan": planned.plan})()
    assert decide.next(line, Outcome.failed(failure), frame, state, rt) == End(
        True, Failure("failed", "no", step="measure")
    )
