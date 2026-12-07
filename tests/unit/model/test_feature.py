from datetime import timedelta

import pytest

from skein.model.feature import (
    Background,
    CodeCondition,
    Control,
    Each,
    Fail,
    Feature,
    GoTo,
    Line,
    Location,
    OutputCondition,
    RetrySpec,
    Return,
    Route,
    Run,
    Scenario,
    SubLines,
)
from skein.model.plan import Reference
from skein.model.serialize import from_json, to_json

LOC = Location("x.feature", 3, 5)
REF = Reference("ref", ("collect", "diff"), optional=True)

SAMPLES = [
    LOC,
    RetrySpec(5, timedelta(seconds=10)),
    CodeCondition("high_risk"),
    CodeCondition(2),
    OutputCondition("total", "<", 60),
    OutputCondition("ok", "is", True),
    OutputCondition("risk", "is", "low"),
    OutputCondition("score", ">=", 2.5),
    Route(CodeCondition("rejected"), "Fix", 3, LOC),
    Route(OutputCondition("total", "<", 60), "Fix", None, LOC),
    GoTo("Assign reviewers"),
    Run("Score"),
    Each("check", REF, "Score one check"),
    Return(REF),
    Fail("no reviewers"),
    REF,
    SubLines(),
    SubLines(
        as_name="collect",
        retry=RetrySpec(5, timedelta(seconds=10)),
        timeout=timedelta(hours=2),
        with_drivers={"gitlab": "gitlab_public"},
        routes=(Route(CodeCondition(2), "Ask", None, LOC),),
        on_fail="Recover",
        keep_going=True,
        doc_string="Pass if ...",
    ),
    Scenario("Main", ("needs:gpu",), (), LOC),
    Background(),
]


def _line(control: Control | None = None) -> Line:
    return Line("Then", "And", "task", "collect {input.mr}", control, SubLines(), (), LOC)


@pytest.mark.parametrize("obj", SAMPLES, ids=lambda o: type(o).__name__)
def test_round_trip(obj: object) -> None:
    assert from_json(type(obj), to_json(obj)) == obj


@pytest.mark.parametrize(
    "control", [None, GoTo("S"), Run("S"), Each("x", REF, "S"), Return(REF), Fail("r")]
)
def test_line_round_trip_with_each_control(control: Control | None) -> None:
    line = _line(control)
    assert from_json(Line, to_json(line)) == line


def test_feature_round_trip() -> None:
    line = _line(GoTo("Other"))
    feature = Feature(
        "Route",
        "Sends each MR.",
        ("needs:network:internal",),
        Background((line,), "Report", LOC),
        (Scenario("Main", (), (line,), LOC), Scenario("Other", (), (), LOC)),
        LOC,
    )
    data = to_json(feature)
    assert from_json(Feature, data) == feature


def test_tagged_unions_and_seconds() -> None:
    data = to_json(_line(GoTo("S")))
    assert data["control"] == {"type": "GoTo", "target": "S"}
    route = Route(CodeCondition(2), "S", None, LOC)
    assert to_json(route)["condition"] == {"type": "CodeCondition", "code": 2}
    assert to_json(RetrySpec(2, timedelta(minutes=1)))["every"] == 60.0
