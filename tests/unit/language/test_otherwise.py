"""`OTHERWISE <the sentence of a step>` under a line and at the end of a scenario (T21.1)."""

from datetime import timedelta

import pytest

from skein.language.parser import parse
from skein.model.feature import Feature, Line, RetrySpec
from skein.model.plan import Problem
from skein.model.serialize import from_json, to_json
from skein.planner.checks import is_reserved
from tests.unit.language.conftest import KEYWORDS


def flow(*lines: str) -> str:
    """A flow with these lines in its first scenario."""
    return "\n".join(["FLOW: X", "  SCENARIO: Main", *lines, "  SCENARIO: Other", "    THEN z", ""])


def read(*lines: str) -> tuple[Feature, list[Problem]]:
    feature, problems = parse(flow(*lines), KEYWORDS)
    assert feature is not None
    return feature, problems


def codes(*lines: str) -> list[str]:
    return [problem.code for problem in read(*lines)[1]]


def of(line: Line) -> Line:
    assert line.sublines.otherwise is not None
    return line.sublines.otherwise


def test_it_stands_after_the_settings_of_the_line_and_before_on() -> None:
    feature, problems = read(
        "    WHEN the model answers {input.text}",
        "      AS [answer]",
        "      WITH the careful model [model_smart]",
        "      REQUIRES [gpu]",
        "      RETRY 3 TIMES EVERY 10s",
        "      TIMEOUT 2min",
        "      ONCE for {input.text}",
        "      OTHERWISE the standard answer for {input.label} is taken",
        "      ON the model is not [!sure]",
        "        GO to [Other]",
    )
    assert problems == []
    line = feature.scenarios[0].lines[0]
    assert line.sublines.as_name == "answer" and len(line.sublines.routes) == 1
    instead = of(line)
    assert instead.keyword == "OTHERWISE" and instead.kind == "otherwise"
    assert instead.text == "the standard answer for {input.label} is taken"
    assert instead.location.line == 10 and instead.control is None


@pytest.mark.parametrize("line", ["GIVEN a", "WHEN a", "THEN a", "WAIT a", "RUN [Other]"])
def test_each_line_that_can_fail_takes_one(line: str) -> None:
    feature, problems = read(f"    {line}", "      OTHERWISE b")
    assert problems == []
    assert of(feature.scenarios[0].lines[0]).text == "b"


def test_its_own_settings_stand_one_step_in() -> None:
    feature, problems = read(
        "    THEN a",
        "      TIMEOUT 1 s",
        "      OTHERWISE b",
        "        WITH the mail archive [archive]",
        "        RETRY 2 TIMES EVERY 1 s",
        "        TIMEOUT 5 s",
        "      ON [failed]",
        "        GO to [Other]",
    )
    assert problems == []
    line = feature.scenarios[0].lines[0]
    own = of(line).sublines
    assert [w.names for w in own.withs] == [("archive",)]
    assert own.retry == RetrySpec(2, timedelta(seconds=1))
    assert own.timeout == timedelta(seconds=5)
    assert line.sublines.timeout == timedelta(seconds=1) and line.sublines.withs == ()


@pytest.mark.parametrize(
    "sub",
    [
        ["        AS [x]"],
        ["        ONCE for the run"],
        ["        REQUIRES [gpu]"],
        ["        ON [failed]", "          GO to [Other]"],
        ["        OTHERWISE c"],
        ['        """', "        text", '        """'],
        ["        | a |"],
    ],
)
def test_no_other_sub_line_stands_under_it(sub: list[str]) -> None:
    assert codes("    THEN a", "      OTHERWISE b", *sub) == ["S034"]


def test_it_is_one_line() -> None:
    assert codes("    THEN a", "      OTHERWISE b", "        and more") == ["S071"]


def test_nothing_stands_under_its_settings() -> None:
    lines = ["    THEN a", "      OTHERWISE b", "        TIMEOUT 1 s", "          WITH [x]"]
    assert codes(*lines) == ["S050"]


@pytest.mark.parametrize(
    "line", ["GO to [Other]", "RETURN {input.x}", 'FAIL "no"', "START a", "WATCH a"]
)
def test_a_line_that_takes_none(line: str) -> None:
    assert codes(f"    {line}", "      OTHERWISE b") == ["S034"]


def test_a_second_one() -> None:
    assert codes("    THEN a", "      OTHERWISE b", "      OTHERWISE c") == ["S031"]


@pytest.mark.parametrize(
    "later",
    [
        ["      AS [x]"],
        ["      WITH [x]"],
        ["      REQUIRES [gpu]"],
        ["      RETRY 2 TIMES EVERY 1 s"],
        ["      TIMEOUT 1 s"],
        ["      ONCE for the run"],
        ['      """', "      text", '      """'],
        ["      | a |"],
    ],
)
def test_only_on_stands_after_it(later: list[str]) -> None:
    _, problems = read("    THEN a", "      OTHERWISE b", *later)
    assert [p.code for p in problems] == ["S082"]
    assert problems[0].location is not None and problems[0].location.line == 5


def test_it_stands_before_every_on() -> None:
    lines = ["    THEN a", "      ON [failed]", "        GO to [Other]", "      OTHERWISE b"]
    assert codes(*lines) == ["S082"]


def test_it_has_a_sentence() -> None:
    assert codes("    THEN a", "      OTHERWISE") == ["S082"]
    assert codes("    THEN a", "    OTHERWISE") == ["S082"]


def test_its_references_are_checked() -> None:
    _, problems = read("    THEN a", "      OTHERWISE b {}")
    assert [p.code for p in problems] == ["S011"]
    assert problems[0].location is not None
    assert (problems[0].location.line, problems[0].location.column) == (4, 19)


# -- at the end of a scenario ------------------------------------------------------


def test_at_the_end_of_a_scenario() -> None:
    feature, problems = read(
        "    THEN a", "    RETURN {input.x}", "    OTHERWISE b", "      TIMEOUT 5 s"
    )
    assert problems == []
    scenario = feature.scenarios[0]
    assert len(scenario.lines) == 2 and scenario.otherwise is not None
    assert scenario.otherwise.text == "b"
    assert scenario.otherwise.sublines.timeout == timedelta(seconds=5)


def test_at_the_end_of_an_outline_before_per() -> None:
    text = (
        "FLOW: X\n  RUN [Each]\n  SCENARIO OUTLINE: Each\n    THEN a\n    OTHERWISE b\n\n"
        "    IN PARALLEL\n    PER [x] IN {input.items}\n      ALLOW {5%} FAILURES\n"
    )
    feature, problems = parse(text, KEYWORDS)
    assert problems == [] and feature is not None
    scenario = feature.scenarios[0]
    assert scenario.otherwise is not None and scenario.per is not None and scenario.parallel


@pytest.mark.parametrize(
    "lines",
    [
        ["    OTHERWISE b", "    THEN a"],
        ["    THEN a", "    OTHERWISE b", "    RETURN {input.x}"],
        ["    THEN a", "    IN PARALLEL", "    OTHERWISE b"],
        ["    THEN a", "    AFTER [Other]", "    OTHERWISE b"],
    ],
)
def test_any_other_place_in_a_scenario(lines: list[str]) -> None:
    assert codes(*lines) == ["S082"]


def test_after_per() -> None:
    text = (
        "FLOW: X\n  SCENARIO OUTLINE: Each\n    THEN a\n    PER [x] IN {input.items}\n"
        "    OTHERWISE b\n"
    )
    assert [p.code for p in parse(text, KEYWORDS)[1]] == ["S082"]


def test_a_second_one_at_the_end() -> None:
    assert codes("    THEN a", "    OTHERWISE b", "    OTHERWISE c") == ["S031"]


@pytest.mark.parametrize(
    "text",
    [
        "FLOW: X\n  THEN a\n  OTHERWISE b\n",
        "FLOW: X\n  BACKGROUND:\n    OTHERWISE b\n  THEN a\n",
        "FLOW: X\n  BACKGROUND:\n    WATCH a\n      OTHERWISE b\n  THEN a\n",
    ],
)
def test_not_under_the_flow_or_the_background(text: str) -> None:
    assert [p.code for p in parse(text, KEYWORDS)[1]] == ["S034"]


# -- the word and the model ----------------------------------------------------------


def test_it_is_a_reserved_word() -> None:
    assert is_reserved("OTHERWISE") and is_reserved("otherwise") and is_reserved("Otherwise")
    assert codes("    THEN a", "      Otherwise b") == ["S069"]


def test_the_model_goes_to_json_and_back() -> None:
    feature, _ = read("    THEN a", "      OTHERWISE b", "        TIMEOUT 1 s", "    OTHERWISE c")
    assert from_json(Feature, to_json(feature)) == feature


def test_a_flow_without_it_has_the_json_of_before() -> None:
    feature, _ = read("    THEN a", "      TIMEOUT 1 s")
    assert "otherwise" not in str(to_json(feature))
