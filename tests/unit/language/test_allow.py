"""`ALLOW {5%} FAILURES` under a `PER` line (docs/20 · Outlines)."""

import pytest

from skein.language.parser import parse
from skein.model.feature import Per
from skein.planner.checks import is_reserved
from tests.unit.language.conftest import KEYWORDS


def per_of(subline: str) -> tuple[Per | None, list[str]]:
    outline = "  SCENARIO OUTLINE: O\n    THEN w\n    PER [x] IN {input.a}\n"
    source = f"FLOW: F\n{outline}      {subline}\n"
    feature, problems = parse(source, KEYWORDS, "f.skein")
    assert feature is not None
    return feature.scenarios[0].per, [p.code for p in problems]


@pytest.mark.parametrize(
    ("text", "passes", "allowed"),
    [
        ("{3}", 10, 3),
        ("{0}", 10, 0),
        ("{20%}", 10, 2),
        ("{5%}", 19, 0),
        ("{5%}", 20, 1),
        ("{0%}", 10, 0),
        ("{100%}", 7, 7),
        ("{0.5%}", 1000, 5),
    ],
)
def test_both_forms(text: str, passes: int, allowed: int) -> None:
    per, codes = per_of(f"ALLOW {text} FAILURES")
    assert codes == [] and per is not None
    assert per.allowance(passes) == allowed


def test_without_allow() -> None:
    per, codes = per_of("SAMPLE 3")
    assert codes == [] and per is not None and per.allowance(3) is None


@pytest.mark.parametrize(
    "text",
    [
        "ALLOW {-1} FAILURES",
        "ALLOW {101%} FAILURES",
        "ALLOW {x} FAILURES",
        "ALLOW {1.5} FAILURES",
        "ALLOW 5% FAILURES",
        "ALLOW {5%}",
        "ALLOW {5%} failures",
        "ALLOW {input.n} FAILURES",
    ],
)
def test_a_bad_value(text: str) -> None:
    assert per_of(text)[1] == ["S038"]


def test_the_word_is_reserved() -> None:
    assert is_reserved("allow")
