"""Which sub-lines may stand under which keyword (T10.4)."""

import re
from pathlib import Path

import pytest

from skein.language.parser import SUBLINE_UNDER, parse
from tests.unit.language.conftest import KEYWORDS as TABLE

DOCS = Path(__file__).resolve().parents[3] / "docs/04-feature-language.md"

# The first cell of each row of the docs table, as the key of SUBLINE_UNDER.
NAMES = {
    "As:": "As:",
    "Retry": "Retry",
    "Timeout": "Timeout",
    "With": "With",
    "On <code>": "On <code> go to:",
    "On <output>": "On <code> go to:",
    "On fail": "On fail go to:",
    "Keep going": "Keep going",
    "In batches of": "In batches of",
    "In chunks of": "In chunks of",
    '"""': '"""',
}

# One example sub-line per key, and one line of each keyword to put it under.
SUBLINES = {
    "As:": "As: name",
    "Retry": "Retry 2 times every 1 s",
    "Timeout": "Timeout 5 s",
    "With": "With model = other",
    "On <code> go to:": "On 2 go to: Other",
    "On fail go to:": "On fail go to: Other",
    "Keep going": "Keep going",
    "In batches of": "In batches of 500",
    "In chunks of": "In chunks of 64 MB",
    '"""': '"""\n      text\n      """',
}
LINES = {
    "When": "When a thing happens",
    "Then": "Then do it",
    "Wait": "Wait until it is done",
    "Run": 'Run "Other"',
    "Each": 'Each x in {input.items} run "Other"',
    "Go to:": "Go to: Other",
    "Return": "Return {input.x}",
    "Fail with": 'Fail with "no"',
}


def docs_table() -> dict[str, frozenset[str]]:
    section = DOCS.read_text().split("### Sub-lines", 1)[1].split("\n\n", 2)[1]
    found: dict[str, frozenset[str]] = {}
    for row in section.splitlines()[2:]:
        first, under = [cell.strip() for cell in row.strip("|").split("|")[:2]]
        key = next(
            (name for prefix, name in NAMES.items() if first.strip("`").startswith(prefix)), None
        )
        if key is None:  # `, at most N times` is part of a route, not a sub-line of a line
            assert first.startswith("`, at most"), first
            continue
        words = set(re.findall(r"`(\w+)`", under))
        if re.search(r"\ba step\b", under):
            words.add("step")
        found[key] = found.get(key, frozenset()) | frozenset(words)
    return found


def test_the_docs_table_and_the_parser_table_agree() -> None:
    assert docs_table() == SUBLINE_UNDER


def problems_of(line: str, subline: str) -> list[str]:
    text = (
        f"Feature: X\n  Scenario: Main\n    {line}\n      {subline}\n"
        "  Scenario: Other\n    Then z\n"
    )
    _, found = parse(text, TABLE)
    return [p.code for p in found]


def held(line_name: str) -> set[str]:
    if line_name in ("Run", "Each"):
        return {line_name}
    if line_name in ("Go to:", "Return", "Fail with"):
        return set()
    return {"step", line_name}


@pytest.mark.parametrize("subline", sorted(SUBLINES))
@pytest.mark.parametrize("line", sorted(LINES))
def test_every_pairing_of_a_subline_and_a_line(subline: str, line: str) -> None:
    codes = problems_of(LINES[line], SUBLINES[subline])
    if held(line) & SUBLINE_UNDER[subline]:
        assert "S034" not in codes, (line, subline, codes)
    else:
        assert "S034" in codes or (subline == "Keep going" and "S033" in codes), (
            line,
            subline,
            codes,
        )
