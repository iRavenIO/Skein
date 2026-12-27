"""The lines of 0.7.0: `ONCE`, `NEEDS`, `REQUIRES` and `SERVE` (docs/20)."""

import json

import pytest

from skein.language.parser import parse
from skein.model.binding import Reference
from skein.model.feature import Feature, Line, Scenario
from skein.model.serialize import from_json, to_json
from tests.unit.language.conftest import KEYWORDS


def codes(text: str) -> list[str]:
    return [p.code for p in parse(text, KEYWORDS)[1]]


def flow(text: str) -> Feature:
    feature, problems = parse(text, KEYWORDS)
    assert problems == [] and feature is not None
    return feature


def line(subline: str, above: str = "THEN a") -> Line:
    return flow(f"FLOW: X\n  SCENARIO: Main\n    {above}\n      {subline}\n").scenarios[0].lines[0]


def scenario(head: str, title: str = "SCENARIO: Main", end: str = "") -> Scenario:
    return flow(f"FLOW: X\n  {title}\n    {head}\n    THEN a\n{end}").scenarios[0]


def under(subline: str, above: str = "THEN a") -> list[str]:
    return codes(f"FLOW: X\n  SCENARIO: Main\n    {above}\n      {subline}\n")


# -- under a line -------------------------------------------------------------


def test_once_with_a_value_and_without_one() -> None:
    once = line("ONCE for the ticket {ticket.id}").sublines.once
    assert once is not None and once.text == "for the ticket {ticket.id}"
    assert once.reference == Reference("ref", ("ticket", "id"))
    for text in ("ONCE", "ONCE for every customer"):
        bare = line(text).sublines.once
        assert bare is not None and bare.reference is None


@pytest.mark.parametrize("text", ["ONCE for [x]", "ONCE for {a.x} and {b.y}", "ONCE [x] {a.x}"])
def test_wrong_marks_of_once(text: str) -> None:
    assert under(text) == ["S070"]


def test_requires_one_tag_or_several() -> None:
    one = line("REQUIRES a big machine [size:large]").sublines.requires
    assert one is not None and one.tags == ("size:large",)
    two = line("REQUIRES [size:large] AND the internal network [network:internal]")
    assert two.sublines.requires is not None
    assert two.sublines.requires.tags == ("size:large", "network:internal")


@pytest.mark.parametrize(
    "text", ["REQUIRES", "REQUIRES gpu", "REQUIRES [a] [b]", "REQUIRES [a] or [b]", "REQUIRES {x}"]
)
def test_wrong_marks_of_requires(text: str) -> None:
    assert under(text) in (["S070"], ["S012"])
    assert under("REQUIRES {a.x}") == ["S070"]


@pytest.mark.parametrize("tag", ["", "two words", "@gpu", ":x"])
def test_a_text_that_is_not_a_tag(tag: str) -> None:
    assert under(f"REQUIRES [{tag}]") == ["S004"]


def test_a_broken_reference_is_reported_once() -> None:
    assert under("ONCE for {}") == ["S011"]
    assert under("ONCE for {a.x") == ["S010"]


@pytest.mark.parametrize("above", ["RUN [Main]", "GO to [Main]", "RETURN {input.x}"])
@pytest.mark.parametrize("subline", ["ONCE for {input.x}", "REQUIRES [gpu]"])
def test_not_under_a_control_line(above: str, subline: str) -> None:
    assert under(subline, above) == ["S034"]


@pytest.mark.parametrize("above", ["START a", "WAIT until a", "WATCH a"])
def test_once_stands_only_under_a_task_line(above: str) -> None:
    assert under("ONCE for {input.x}", above) == ["S034"]
    assert under("REQUIRES [gpu]", above) == []


@pytest.mark.parametrize("subline", ["NEEDS {x}", "SERVE [x]"])
def test_needs_and_serve_are_no_sub_lines_of_a_line(subline: str) -> None:
    assert under(subline) == ["S034"]


def test_a_sub_line_twice() -> None:
    assert under("ONCE\n      ONCE for {input.x}") == ["S031"]
    assert under("REQUIRES [a]\n      REQUIRES [b]") == ["S031"]


# -- under a title ------------------------------------------------------------


def test_needs_one_input_and_a_sentence() -> None:
    one = scenario("NEEDS {item}").needs
    assert one is not None and one.names == ("item",) and one.sentence == "{item}"
    two = scenario("NEEDS {item} because {reason}").needs
    assert two is not None and two.names == ("item", "reason")
    assert two.sentence == "{item} because {reason}"


@pytest.mark.parametrize(
    "text",
    ["NEEDS", "NEEDS an item", "NEEDS {a.b}", "NEEDS {a?}", "NEEDS {input.a}", "NEEDS [a]"]
    + ["NEEDS {a} and {a}", "NEEDS {a} [b]"],
)
def test_wrong_marks_of_needs(text: str) -> None:
    assert codes(f"FLOW: X\n  SCENARIO: Main\n    {text}\n    THEN a\n") == ["S070"]


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
def test_the_order_under_a_title_is_free(order: tuple[int, int, int]) -> None:
    head = ["NEEDS {item}", "ONCE for {item.id}", "REQUIRES [gpu]"]
    found = scenario("\n    ".join(head[i] for i in order))
    assert found.needs is not None and found.requires is not None and found.once is not None
    assert [x.text for x in found.lines] == ["a"]


def test_an_outline_has_them_too() -> None:
    found = scenario(
        "NEEDS {list}\n    ONCE for {x}", "SCENARIO OUTLINE: Each", "    PER [x] IN {list}\n"
    )
    assert found.needs is not None and found.once is not None and found.per is not None


@pytest.mark.parametrize("text", ["NEEDS {x}", "ONCE for {input.x}", "REQUIRES [gpu]"])
def test_the_head_of_a_scenario_is_before_its_first_line(text: str) -> None:
    assert codes(f"FLOW: X\n  SCENARIO: Main\n    THEN a\n    {text}\n") == ["S034"]
    assert codes(f"FLOW: X\n  SCENARIO: Main\n    {text}\n    {text}\n    THEN a\n") == ["S031"]
    deeper = f"FLOW: X\n  SCENARIO: Main\n    {text}\n      AS [x]\n    THEN a\n"
    assert codes(deeper) == ["S050"]


@pytest.mark.parametrize("text", ["NEEDS {x}", "ONCE for {x}", "REQUIRES [gpu]", "SERVE [m]"])
def test_not_under_per(text: str) -> None:
    flow_text = (
        f"FLOW: X\n  SCENARIO OUTLINE: A\n    THEN a\n    PER [x] IN {{input.x}}\n      {text}\n"
    )
    assert codes(flow_text) == ["S034"]


# -- under FLOW and in BACKGROUND ---------------------------------------------


def test_requires_under_the_flow() -> None:
    found = flow("FLOW: X\n  What it does.\n  REQUIRES [gpu]\n  THEN a\n")
    assert found.requires is not None and found.requires.tags == ("gpu",)
    assert found.description == "What it does."
    same = flow("FLOW: X\n  REQUIRES [gpu]\n  What it does.\n\n  SCENARIO: A\n    THEN a\n")
    assert same.requires is not None and same.description == "What it does."


def test_requires_under_the_flow_comes_first_and_once() -> None:
    assert codes("FLOW: X\n  THEN a\n  REQUIRES [gpu]\n") == ["S034"]
    assert codes("FLOW: X\n  SCENARIO: A\n    THEN a\n  REQUIRES [gpu]\n") == ["S034"]
    assert codes("FLOW: X\n  REQUIRES [gpu]\n  REQUIRES [b]\n  THEN a\n") == ["S031"]


@pytest.mark.parametrize("text", ["NEEDS {x}", "ONCE for {input.x}", "SERVE [m]"])
def test_the_others_do_not_stand_under_the_flow(text: str) -> None:
    assert codes(f"FLOW: X\n  {text}\n  THEN a\n") == ["S034"]


def test_serve_in_background() -> None:
    found = flow(
        "FLOW: X\n  BACKGROUND:\n    SERVE the model [timestral]\n    SERVE [db]\n  THEN a\n"
    )
    assert [s.name for s in found.background.serves] == ["timestral", "db"]


@pytest.mark.parametrize(
    ("text", "code"),
    [("SERVE a model", "S070"), ("SERVE [a] AND [b]", "S070"), ("SERVE [a b]", "S070")]
    + [("SERVE [a]\n    SERVE [a]", "S031"), ("ONCE for {input.x}", "S034")]
    + [("NEEDS {x}", "S034"), ("REQUIRES [gpu]", "S034")],
)
def test_what_background_refuses(text: str, code: str) -> None:
    assert codes(f"FLOW: X\n  BACKGROUND:\n    {text}\n  THEN a\n") == [code]


def test_serve_only_in_background() -> None:
    assert codes("FLOW: X\n  SCENARIO: A\n    SERVE [m]\n    THEN a\n") == ["S034"]


# -- JSON ---------------------------------------------------------------------


def test_round_trip_to_json() -> None:
    found = flow(
        "FLOW: X\n  REQUIRES [a]\n  BACKGROUND:\n    SERVE [m]\n  THEN a\n    ONCE for {input.x}\n"
        "    REQUIRES [b] AND [c]\n  SCENARIO: S\n    NEEDS {i} because {r}\n    ONCE for {i}\n"
        "    REQUIRES [d]\n    THEN b\n"
    )
    assert from_json(Feature, json.loads(json.dumps(to_json(found)))) == found


def test_a_flow_without_them_has_the_json_of_before() -> None:
    """The hash of the plan is made of it, so a run of an older version still resumes."""
    text = json.dumps(to_json(flow("FLOW: X\n  THEN a\n  SCENARIO: S\n    THEN b\n")))
    assert not any(f'"{name}"' in text for name in ("once", "requires", "needs", "serves"))
