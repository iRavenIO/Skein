"""`WITH … [binding]`: the driver that gets the binding is found by its contract (docs/20)."""

from skein.model.definitions import CapabilityDef, DriverDef
from skein.model.plan import BoundLine, Problem
from skein.planner.checks import resolve_drivers
from tests.unit.planner.helpers import build, line_of, step_of

ASK = CapabilityDef("ask", read_only=True)
FIND = CapabilityDef("find", read_only=True)
MODEL = DriverDef("models:Model", capabilities=(ASK,))
SEARCH = DriverDef("searches:Search", capabilities=(FIND,))
CONTRACTS = {"model": MODEL, "fast": MODEL, "smart": MODEL, "search": SEARCH, "index": SEARCH}
Drivers = dict[str, tuple[str, ...]]
BOTH: Drivers = {"model": ("ask",), "search": ("find",)}


def resolve(
    withs: str,
    drivers: Drivers,
    contracts: dict[str, DriverDef] = CONTRACTS,
) -> tuple[BoundLine, list[Problem]]:
    graph, plan = build(
        f"FLOW: F\n  SCENARIO: Main\n    THEN work\n{withs}", fields={"work": {"drivers": drivers}}
    )
    return resolve_drivers(line_of(graph, "work"), step_of(plan, "work"), contracts)


def test_the_binding_goes_to_the_driver_of_its_contract() -> None:
    line, problems = resolve("      WITH the fast model [fast]\n", BOTH)
    assert problems == [] and line.safe
    assert line.drivers == {"model": "fast", "search": "search"}
    assert line.line.sublines.with_drivers == {"model": "fast"}


def test_a_line_per_driver() -> None:
    line, problems = resolve("      WITH [index]\n      WITH [smart]\n", BOTH)
    assert problems == [] and line.drivers == {"model": "smart", "search": "index"}


def test_two_lines_for_one_driver() -> None:
    line, problems = resolve("      WITH [fast]\n      WITH [smart]\n", BOTH)
    assert [p.code for p in problems] == ["S037"]
    assert problems[0].location is not None and problems[0].location.line == 5
    assert "the driver model: fast and smart" in problems[0].message and not line.safe


def test_no_driver_of_the_step_has_the_contract() -> None:
    line, (problem,) = resolve("      WITH [index]\n", {"model": ("ask",)})
    assert problem.code == "P045" and not line.safe
    assert problem.message == "index is a Search, and no driver of the step work asks for one"
    assert problem.hint == "Drivers of this step: model (Model)."


def test_two_drivers_of_the_contract() -> None:
    _, problems = resolve("      WITH [fast]\n", {"writer": ("ask",), "judge": ("ask",)})
    found = next(p for p in problems if p.code == "P045")
    assert "more than one driver (writer, judge)" in found.message
    assert found.hint == "Drivers of this step: writer (any with ask), judge (any with ask)."


def test_a_name_that_is_no_binding() -> None:
    line, (problem,) = resolve("      WITH [absent]\n", BOTH)
    assert problem.code == "P015" and not line.safe
    assert "fast" in (problem.hint or "")


def test_a_driver_that_the_project_does_not_bind_itself() -> None:
    """It takes any contract that has what the step calls."""
    only = {"fast": MODEL}
    line, problems = resolve("      WITH [fast]\n", {"writer": ("ask",)}, only)
    assert problems == [] and line.drivers == {"writer": "fast"}
    _, problems = resolve("      WITH [fast]\n", {"writer": ("find",)}, only)
    assert [p.code for p in problems] == ["P015", "P045"]


def test_several_names_without_a_sentence_of_the_step() -> None:
    _, problems = resolve("      WITH [fast] and [smart]\n", BOTH)
    assert [p.code for p in problems] == ["P045"]
