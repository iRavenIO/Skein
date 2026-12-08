from pathlib import Path
from typing import Any, cast

import pytest

from skein import Skein
from skein.engine import decide
from skein.engine.frames import End, Jump, Next, RunState
from skein.engine.runtime import EngineRuntime
from skein.model.context import RunContext
from skein.model.definitions import StepDef
from skein.model.feature import CodeCondition, OutputCondition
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


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (CodeCondition(2), True),
        (CodeCondition(0), False),
        (CodeCondition("high_risk"), True),
        (CodeCondition("other"), False),
        (OutputCondition("risk", "is", "high"), True),
        (OutputCondition("risk", "is not", "high"), False),
        (OutputCondition("total", "is", 55), True),
        (OutputCondition("ok", "is", True), True),
        (OutputCondition("ok", "is not", False), True),
        (OutputCondition("total", "<", 60), True),
        (OutputCondition("total", "<=", 55), True),
        (OutputCondition("total", ">", 55), False),
        (OutputCondition("total", ">=", 55), True),
        (OutputCondition("ratio", "<", 1), True),
        (OutputCondition("risk", "contains", "ig"), True),
        (OutputCondition("files", "contains", "a.py"), True),
        (OutputCondition("files", "contains", "b.py"), False),
        (OutputCondition("missing", "is", "x"), False),
    ],
)
def test_each_operator(condition: Any, expected: bool) -> None:
    assert matches(condition, RESULT, STEP) is expected


def test_plan_time_problems() -> None:
    assert problem(CodeCondition(3), STEP) is not None
    assert problem(CodeCondition("nope"), STEP) is not None
    assert problem(OutputCondition("nope", "is", 1), STEP) is not None
    assert problem(OutputCondition("risk", "<", 1), STEP) is not None
    assert problem(OutputCondition("total", "contains", 1), STEP) is not None
    assert problem(OutputCondition("total", "is", "x"), STEP) is not None
    assert problem(OutputCondition("total", "<", 60), STEP) is None
    assert problem(CodeCondition(0), STEP) is None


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


ROUTED = """Feature: Routes
  Scenario: Main
    Then measure {input.n}
      On big go to: Big
      On total < 5 go to: Small
      On total < 8 go to: Medium
    Then note main
  Scenario: Big
    Then note big
      As: note_big
  Scenario: Small
    Then note small
      As: note_small
  Scenario: Medium
    Then note medium
      As: note_medium
    Go to: Big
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
        "Feature: Bad\n  Scenario: Main\n    Then measure 1\n"
        "      On huge go to: Other\n      On size > 1 go to: Other\n"
        "    Go to: Other\n      On 0 go to: Other\n"
        "  Scenario: Other\n    Then note x\n"
    )
    codes = [p.code for p in project.plan(path).problems]
    assert codes.count("P026") == 3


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
