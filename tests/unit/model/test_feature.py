from datetime import timedelta

import pytest

from skein.model.binding import Literal, Table, Template
from skein.model.feature import (
    ROOT,
    Background,
    Condition,
    Control,
    Fail,
    Feature,
    GoTo,
    Line,
    Location,
    Per,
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
    Condition("failed"),
    Condition("true", "valid"),
    Condition("false", "valid"),
    Condition("true", "high_risk"),
    Condition("code", "2"),
    Condition("compare", "total", "<", 60),
    Condition("compare", "ok", "=", True),
    Condition("compare", "risk", "!=", "low"),
    Condition("compare", "score", ">=", 2.5),
    Condition("compare", "tags", "contains", "a b"),
    Route(Condition("true", "rejected"), "Fix", 3, LOC),
    Route(Condition("compare", "total", "<", 60), "Fix", None, LOC),
    Route(Condition("failed"), "Recover", None, LOC),
    GoTo("Assign reviewers"),
    GoTo("Fix", 3),
    Run("Score"),
    Per("check", REF, 10, None, 20, True, LOC),
    Per("check", REF),
    Table(("a", "b"), ((Literal("x"), REF), (Template(("t ", REF)), Literal(2)))),
    Return(REF),
    Fail("no reviewers"),
    REF,
    SubLines(),
    SubLines(
        as_name="collect",
        retry=RetrySpec(5, timedelta(seconds=10)),
        timeout=timedelta(hours=2),
        with_drivers={"gitlab": "gitlab_public"},
        routes=(
            Route(Condition("code", "2"), "Ask", None, LOC),
            Route(Condition("failed"), "R", None, LOC),
        ),
        doc_string="Pass if ...",
        table=Table(("a",), ((Literal("x"),),)),
    ),
    Scenario("Main", ("needs:gpu",), (), LOC),
    Scenario("Outline", (), (), LOC, True, Per("t", REF, 2, None, 3, False, LOC)),
    Background(),
    Background((), "Report", LOC),
]


def _line(control: Control | None = None) -> Line:
    return Line("Then", "And", "task", "collect {input.mr}", control, SubLines(), (), LOC)


@pytest.mark.parametrize("obj", SAMPLES, ids=lambda o: type(o).__name__)
def test_round_trip(obj: object) -> None:
    assert from_json(type(obj), to_json(obj)) == obj


@pytest.mark.parametrize(
    "control", [None, GoTo("S"), GoTo("S", 2), Run("S"), Return(REF), Fail("r")]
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


def test_feature_round_trip_with_root() -> None:
    line = _line(Run("Other"))
    root = Scenario(ROOT, (), (line,), LOC)
    feature = Feature("F", "", (), Background(), (Scenario("Other", (), (), LOC),), LOC, root)
    assert from_json(Feature, to_json(feature)) == feature
    assert from_json(Feature, to_json(feature)).root == root
    plain = Feature("F", "", (), Background(), (), LOC)
    assert from_json(Feature, to_json(plain)).root is None


def test_tagged_unions_and_seconds() -> None:
    data = to_json(_line(GoTo("S")))
    assert data["control"] == {"type": "GoTo", "target": "S", "cap": None}
    route = Route(Condition("code", "2"), "S", None, LOC)
    assert to_json(route)["condition"] == {"kind": "code", "name": "2", "op": "", "value": None}
    assert to_json(RetrySpec(2, timedelta(minutes=1)))["every"] == 60.0
