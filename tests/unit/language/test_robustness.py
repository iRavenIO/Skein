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
        "FLOW: X\n  SCENARIO: Main\n    THEN a\n"
        '     """\n      body\n      """\n    THEN b\n    THEN c\n'
    )
    feature, problems = parse(text, KEYWORDS)
    assert feature is not None
    assert [p.code for p in problems] == ["S002"]
    assert [line.text for line in feature.scenarios[0].lines] == ["a", "b", "c"]
    doc = feature.scenarios[0].lines[0].sublines.doc_string
    assert doc is not None and doc.strip() == "body"


def test_the_lexer_keeps_a_misindented_fence_as_a_doc_string() -> None:
    lines, problems = lex('FLOW: X\n  SCENARIO: Main\n    THEN a\n     """\n     x\n     """\n')
    assert [p.code for p in problems] == ["S002"]
    assert [line.kind for line in lines] == ["line", "line", "line", "doc"]


def test_two_doc_strings_under_one_line_are_a_problem_not_an_exception() -> None:
    text = 'FLOW: X\n  SCENARIO: Main\n    THEN a\n      """\n      """\n      """\n      """\n'
    assert codes(text) == ["S035"]


def test_two_non_empty_doc_strings_are_a_problem() -> None:
    text = (
        'FLOW: X\n  SCENARIO: Main\n    THEN a\n      """\n      one\n      """\n'
        '      """\n      two\n      """\n'
    )
    assert codes(text) == ["S035"]


def test_a_watch_line_in_background_has_its_own_tags() -> None:
    text = (
        "FLOW: X\n  BACKGROUND:\n    WATCH every step\n      REQUIRES [gpu]\n"
        "  SCENARIO: Main\n    THEN a\n"
    )
    feature, problems = parse(text, KEYWORDS)
    assert problems == [] and feature is not None
    requires = feature.background.watch_lines[0].sublines.requires
    assert requires is not None and requires.tags == ("gpu",)


@pytest.mark.parametrize(
    "text",
    [
        "@needs:gpu\nFLOW: X\n  THEN a\n",
        "FLOW: X\n  @needs:gpu\n  THEN a\n",
        "FLOW: X\n\n  @needs:gpu\n  SCENARIO: Main\n    THEN a\n",
        "FLOW: X\n  THEN a\n    @needs:gpu\n",
        "FLOW: X\n  BACKGROUND:\n    WATCH every step\n    @needs:gpu\n  THEN a\n",
        "FLOW: X\n  THEN a\n@needs:gpu\n",
        "FLOW: X\n  THEN a\n  @slow\n",
    ],
)
def test_a_tag_line_is_the_old_form(text: str) -> None:
    _, problems = parse(text, KEYWORDS)
    assert [p.code for p in problems] == ["S040"]
    hint = problems[0].hint or ""
    assert "REQUIRES [" in hint and "`skein migrate requires`" in hint


def test_an_old_line_with_several_tags_names_them_all() -> None:
    _, problems = parse("@needs:gpu @needs:size:large\nFLOW: X\n  THEN a\n", KEYWORDS)
    assert "REQUIRES [gpu] AND [size:large]" in (problems[0].hint or "")


@pytest.mark.parametrize("block", ['    """\n    text\n    """\n', "    | a |\n"])
def test_a_block_under_background_belongs_under_a_line(block: str) -> None:
    assert codes(f"FLOW: X\n  BACKGROUND:\n{block}  THEN a\n") == ["S030"]


def test_a_second_background_on_fail_is_a_problem() -> None:
    text = (
        "FLOW: X\n  BACKGROUND:\n    ON [failed]\n"
        "      GO to [A]\n    ON [failed]\n      GO to [B]\n"
        "  SCENARIO: Main\n    THEN a\n"
    )
    assert codes(text) == ["S036"]


def test_a_with_line_names_bindings_only() -> None:
    def under(text: str) -> list[str]:
        return codes(f"FLOW: X\n  SCENARIO: Main\n    THEN a\n      {text}\n")

    # Two lines for one driver are S037, which the planner finds (test_with_v070.py).
    assert under("WITH the fast [one]\n      WITH [two]") == []
    for text in ("WITH", "WITH one", "WITH {config.x}", "WITH [one] {config.x}", "WITH [a b]"):
        assert under(text) == ["S070"], text
    _, (old,) = parse("FLOW: X\n  THEN a\n    WITH model = one\n", KEYWORDS)
    assert old.code == "S070" and "skein migrate with" in (old.hint or "")
    assert "[one]" in (old.hint or "")


def test_and_after_a_line_that_did_not_parse_takes_its_keyword() -> None:
    text = "FLOW: X\n  SCENARIO: Main\n    THEN a\n    RUN oops\n    AND b\n"
    feature, problems = parse(text, KEYWORDS)
    assert feature is not None
    # `AND b` follows a control line, so it repeats no step keyword (docs/20 · Step lines
    # and kinds): S060, where 0.2.0 made it a broken Run line (S020).
    assert [p.code for p in problems] == ["S070", "S060"]
    assert [(line.keyword, line.text) for line in feature.scenarios[0].lines] == [("THEN", "a")]


@pytest.mark.parametrize("name", ["route-new-mr", "readiness", "triage"])
def test_the_parser_never_raises_on_a_truncated_feature(name: str) -> None:
    text = (FIXTURES / f"{name}.skein").read_text()
    lines = text.split("\n")
    for cut in range(len(lines) + 1):
        parse("\n".join(lines[:cut]), KEYWORDS)
    for cut in range(len(text) + 1):
        parse(text[:cut], KEYWORDS)
