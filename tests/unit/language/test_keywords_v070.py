"""`ONCE`, `NEEDS`, `REQUIRES`, `SERVE` and `OTHERWISE` are keywords and reserved words."""

import pytest

from skein.language.keywords import SOFT_KEYWORDS, miscased
from skein.language.parser import parse
from skein.planner.checks import is_reserved
from tests.unit.language.conftest import KEYWORDS

NEW = ("ONCE", "NEEDS", "REQUIRES", "SERVE", "OTHERWISE")


@pytest.mark.parametrize("word", NEW)
def test_a_new_keyword_is_reserved_in_any_letter_case(word: str) -> None:
    assert word in SOFT_KEYWORDS
    assert is_reserved(word) and is_reserved(word.lower()) and is_reserved(word.title())


@pytest.mark.parametrize("word", NEW)
def test_in_small_letters_it_is_an_ordinary_word(word: str) -> None:
    assert miscased(f"{word.lower()} more", KEYWORDS) is None
    text = f"FLOW: X\n  SCENARIO: Main\n    THEN the report\n      {word.lower()} is written\n"
    feature, problems = parse(text, KEYWORDS)
    assert problems == [] and feature is not None
    assert feature.scenarios[0].lines[0].text == f"the report {word.lower()} is written"


@pytest.mark.parametrize("word", NEW)
def test_mixed_letters_are_s069(word: str) -> None:
    text = f"FLOW: X\n  SCENARIO: Main\n    THEN a\n      {word.title()} [x]\n"
    _, problems = parse(text, KEYWORDS)
    assert "S069" in [p.code for p in problems]
    text = f"FLOW: X\n  SCENARIO: Main\n    {word.title()} {{x}}\n    THEN a\n"
    _, problems = parse(text, KEYWORDS)
    assert "S069" in [p.code for p in problems]
