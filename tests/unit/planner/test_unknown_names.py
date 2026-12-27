"""Every scenario name used as a target must exist; `With` must name a fitting binding (T10.4)."""

from pathlib import Path

import pytest

from skein import Skein
from tests.features.support import copy_sample, feature

INPUTS = {"repo": "pet-shop", "mr_iid": 42, "event": "merge_request_event", "project": "pet-shop"}


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    return copy_sample(tmp_path)


def problems(sample: Path, body: str) -> list[tuple[str, str, int | None]]:
    found = Skein(sample).plan(feature(sample, body), INPUTS).problems
    return [(p.code, p.message, p.location.line if p.location else None) for p in found]


def test_a_route_to_a_missing_scenario(sample: Path) -> None:
    found = problems(
        sample,
        "  SCENARIO: Main\n    THEN score the check x\n"
        "      ON [value > 1]\n        GO to [Nowhere]\n",
    )
    assert [(c, line) for c, m, line in found if "Nowhere" in m] == [("K004", 4)]


def test_a_line_on_fail_to_a_missing_scenario(sample: Path) -> None:
    found = problems(
        sample,
        "  SCENARIO: Main\n    THEN score the check x\n"
        "      ON [failed]\n        GO to [Nowhere]\n",
    )
    # Reported at the ON line of the route: the local handler is a route now (docs/20 · Sub-lines).
    assert [(c, line) for c, m, line in found if "Nowhere" in m] == [("K004", 4)]


def test_a_background_on_fail_to_a_missing_scenario(sample: Path) -> None:
    found = problems(
        sample,
        "  BACKGROUND:\n    ON [failed]\n      GO to [Nowhere]\n"
        "  SCENARIO: Main\n    THEN score the check x\n",
    )
    assert [(c, line) for c, m, line in found if "Nowhere" in m] == [("K004", 2)]


def test_the_hint_names_the_closest_scenario(sample: Path) -> None:
    found = Skein(sample).plan(
        feature(
            sample,
            "  SCENARIO: Main\n    THEN score the check x\n"
            "      ON [failed]\n        GO to [Recovr]\n"
            "  SCENARIO: Recover\n    THEN score the check y\n",
        ),
        INPUTS,
    )
    (problem,) = [p for p in found.problems if p.code == "K004"]
    assert "Recover" in (problem.hint or "")


def test_go_to_run_and_each_are_still_checked(sample: Path) -> None:
    found = problems(
        sample,
        "  SCENARIO: Main\n    RUN [Nowhere]\n    GO to [Elsewhere]\n",
    )
    assert sorted(m for c, m, _ in found if c == "K004") == [
        "unknown scenario 'Elsewhere'",
        "unknown scenario 'Nowhere'",
    ]


def test_with_a_missing_binding(sample: Path) -> None:
    found = problems(
        sample,
        "  SCENARIO: Main\n    THEN score the check x\n      WITH [absent]\n",
    )
    assert [c for c, _, _ in found] == ["P015"]


def test_with_a_binding_of_another_contract(sample: Path) -> None:
    found = problems(
        sample,
        "  SCENARIO: Main\n    THEN score the check x\n      WITH [chat]\n",
    )
    assert [c for c, _, _ in found] == ["P045"]  # P016 is of the binding by default
    assert "score" in found[0][1] and "Chat" in found[0][1]
