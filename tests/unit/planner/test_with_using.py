"""A `WITH` line with several bindings, read by the `using` sentence of the step (docs/20)."""

from skein.model.plan import BoundLine, Problem
from skein.planner.checks import resolve_drivers
from tests.unit.planner.helpers import build, line_of, step_of
from tests.unit.planner.test_with_v070 import CONTRACTS, Drivers

SENTENCE = "[writer] writes and [judge] checks"
TWO: Drivers = {"writer": ("ask",), "judge": ("ask",)}


def resolve(
    withs: str, drivers: Drivers = TWO, using: str = SENTENCE
) -> tuple[BoundLine, list[Problem]]:
    graph, plan = build(
        f"FLOW: F\n  SCENARIO: Main\n    THEN work\n{withs}",
        fields={"work": {"drivers": drivers, "using": using}},
    )
    return resolve_drivers(line_of(graph, "work"), step_of(plan, "work"), CONTRACTS)


def test_each_driver_gets_the_binding_at_its_place() -> None:
    line, problems = resolve("      WITH [fast] writes and [smart] checks\n")
    assert problems == [] and line.safe
    assert line.drivers == {"writer": "fast", "judge": "smart"}


def test_other_words_give_the_sentence_expected() -> None:
    _, problems = resolve("      WITH [fast] checks and [smart] writes\n")
    problem = next(p for p in problems if p.code == "P045")
    assert problem.location is not None
    assert problem.location.line == 4
    assert SENTENCE in (problem.hint or "")


def test_a_step_without_a_sentence() -> None:
    _, problems = resolve("      WITH [fast] writes and [smart] checks\n", using="")
    problem = next(p for p in problems if p.code == "P045")
    assert "no sentence" in problem.message


def test_a_driver_the_line_does_not_name_keeps_the_binding_of_its_name() -> None:
    drivers: Drivers = {**TWO, "search": ("find",)}
    line, problems = resolve("      WITH [fast] writes and [smart] checks\n", drivers)
    assert problems == []
    assert line.drivers == {"writer": "fast", "judge": "smart", "search": "search"}


def test_a_binding_of_another_contract() -> None:
    _, problems = resolve("      WITH [fast] writes and [index] checks\n")
    problem = next(p for p in problems if p.code == "P045")
    assert "the driver judge of the step work does not take" in problem.message


def test_a_name_that_is_no_binding() -> None:
    _, problems = resolve("      WITH [fast] writes and [absent] checks\n")
    assert any(p.code == "P015" and "absent" in p.message for p in problems)


def test_a_driver_without_a_binding_shows_the_sentence() -> None:
    _, problems = resolve("")
    assert {p.code for p in problems} == {"P015"}
    assert all(f"WITH {SENTENCE}" in (p.hint or "") for p in problems)


def test_a_second_line_for_the_same_driver() -> None:
    drivers: Drivers = {"model": ("ask",), "search": ("find",)}
    withs = "      WITH [fast] reads [index]\n      WITH [smart]\n"
    _, problems = resolve(withs, drivers, "[model] reads [search]")
    assert [p.code for p in problems] == ["S037"]


def test_one_name_needs_no_sentence() -> None:
    line, problems = resolve("      WITH the good one [smart]\n", {"model": ("ask",)}, "[model]")
    assert problems == [] and line.drivers == {"model": "smart"}
