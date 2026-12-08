"""Lexer and parser bugs of the 0.1.0 review (T10.6)."""

from pathlib import Path

import pytest

from skein.language.lexer import lex
from skein.language.parser import parse
from tests.unit.language.conftest import KEYWORDS

FIXTURES = Path(__file__).parent / "fixtures"


def codes(text: str) -> list[str]:
    feature, problems = parse(text, KEYWORDS)
    assert feature is not None
    return [p.code for p in problems]


def test_a_misindented_doc_string_still_closes_where_it_is_closed() -> None:
    text = (
        "Feature: X\n  Scenario: Main\n    Then a\n"
        '     """\n      body\n      """\n    Then b\n    Then c\n'
    )
    feature, problems = parse(text, KEYWORDS)
    assert feature is not None
    assert [p.code for p in problems] == ["S002"]
    assert [line.text for line in feature.scenarios[0].lines] == ["a", "b", "c"]
    doc = feature.scenarios[0].lines[0].sublines.doc_string
    assert doc is not None and doc.strip() == "body"


def test_the_lexer_keeps_a_misindented_fence_as_a_doc_string() -> None:
    lines, problems = lex('Feature: X\n  Scenario: Main\n    Then a\n     """\n     x\n     """\n')
    assert [p.code for p in problems] == ["S002"]
    assert [line.kind for line in lines] == ["line", "line", "line", "doc"]


def test_two_doc_strings_under_one_line_are_a_problem_not_an_exception() -> None:
    text = 'Feature: X\n  Scenario: Main\n    Then a\n      """\n      """\n      """\n      """\n'
    assert codes(text) == ["S035"]


def test_two_non_empty_doc_strings_are_a_problem() -> None:
    text = (
        'Feature: X\n  Scenario: Main\n    Then a\n      """\n      one\n      """\n'
        '      """\n      two\n      """\n'
    )
    assert codes(text) == ["S035"]


def test_needs_tag_above_a_watch_line_in_background() -> None:
    text = (
        "Feature: X\n  Background:\n    @needs:gpu\n    Watch every step\n"
        "  Scenario: Main\n    Then a\n"
    )
    feature, problems = parse(text, KEYWORDS)
    assert problems == [] and feature is not None
    assert feature.background.watch_lines[0].tags == ("needs:gpu",)


def test_a_tag_in_background_above_nothing_is_still_dangling() -> None:
    text = (
        "Feature: X\n  Background:\n    Watch every step\n    @needs:gpu\n"
        "  Scenario: Main\n    Then a\n"
    )
    assert codes(text) == ["S040"]


def test_a_second_background_on_fail_is_a_problem() -> None:
    text = (
        "Feature: X\n  Background:\n    On fail go to: A\n    On fail go to: B\n"
        "  Scenario: Main\n    Then a\n"
    )
    assert codes(text) == ["S036"]


def test_a_second_with_for_the_same_driver_is_a_problem() -> None:
    text = (
        "Feature: X\n  Scenario: Main\n    Then a\n      With model = one\n      With model = two\n"
    )
    assert codes(text) == ["S037"]
    other = (
        "Feature: X\n  Scenario: Main\n    Then a\n      With model = one\n      With chat = two\n"
    )
    assert codes(other) == []


def test_and_after_a_line_that_did_not_parse_takes_its_keyword() -> None:
    text = "Feature: X\n  Scenario: Main\n    Then a\n    Run oops\n    And b\n"
    feature, problems = parse(text, KEYWORDS)
    assert feature is not None
    # `And b` repeats `Run`, so it is a broken Run line too, not a Then line.
    assert [p.code for p in problems] == ["S020", "S020"]
    assert [(line.keyword, line.text) for line in feature.scenarios[0].lines] == [("Then", "a")]


@pytest.mark.parametrize("name", ["route-new-mr", "readiness"])
def test_the_parser_never_raises_on_a_truncated_feature(name: str) -> None:
    text = (FIXTURES / f"{name}.feature").read_text()
    lines = text.split("\n")
    for cut in range(len(lines) + 1):
        parse("\n".join(lines[:cut]), KEYWORDS)
    for cut in range(len(text) + 1):
        parse(text[:cut], KEYWORDS)
