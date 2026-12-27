"""Which sub-lines may stand under which keyword (T10.4, T13.4)."""

import re
from pathlib import Path

import pytest

from skein.language.parser import PER_SUBLINES, SUBLINE_UNDER, parse
from tests.unit.language.conftest import KEYWORDS as TABLE

DOCS = Path(__file__).resolve().parents[3] / "docs/20-language.md"

# The first cell of each row of the docs table, as the key of SUBLINE_UNDER.
NAMES = {
    "AS": "AS",
    "ONCE": "ONCE",  # before ON, which it starts with
    "ON": "ON",
    "RETRY": "RETRY",
    "TIMEOUT": "TIMEOUT",
    "WITH": "WITH",
    "REQUIRES": "REQUIRES",
    "OTHERWISE": "OTHERWISE",
    '"""': '"""',
    "\\|": "|",
}

# One example sub-line per key, and one line of each keyword to put it under.
SUBLINES = {
    "AS": "AS [name]",
    "ON": "ON [failed]\n        GO to [Other]",
    "RETRY": "RETRY 2 TIMES EVERY 1 s",
    "TIMEOUT": "TIMEOUT 5 s",
    "WITH": "WITH [other]",
    "ONCE": "ONCE for {input.x}",
    "REQUIRES": "REQUIRES [gpu]",
    "OTHERWISE": "OTHERWISE do another",
    '"""': '"""\n      text\n      """',
    "|": "| a |\n      | b |",
}
LINES = {
    "START": "START a thing happens",
    "THEN": "THEN do it",
    "WAIT": "WAIT until it is done",
    "WATCH": "WATCH every step",
    "RUN": "RUN [Other]",
    "GO": "GO to [Other]",
    "RETURN": "RETURN {input.x}",
    "FAIL": 'FAIL with "no"',
}


def docs_table() -> dict[str, frozenset[str]]:
    section = DOCS.read_text().split("## Sub-lines", 1)[1].split("\n\n", 2)[1]
    found: dict[str, frozenset[str]] = {}
    for row in section.splitlines()[2:]:
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", row.strip())[1:-1]]
        first, under = cells[0].strip("`"), cells[1]
        key = next((name for prefix, name in NAMES.items() if first.startswith(prefix)), None)
        assert key is not None, first
        words = set(re.findall(r"`(\w+)`", under)) - {"BACKGROUND"}  # the parser checks it apart
        if re.search(r"\ba step line\b", under):
            words.add("step")
        found[key] = found.get(key, frozenset()) | frozenset(words)
    return found


def test_the_docs_table_and_the_parser_table_agree() -> None:
    assert docs_table() == SUBLINE_UNDER


def test_the_per_sub_lines_are_those_of_the_docs() -> None:
    section = DOCS.read_text().split("### Sub-lines of `PER`", 1)[1].split("\n\n", 2)[1]
    first_cells = [row.split("|")[1].strip().strip("`") for row in section.splitlines()[2:]]
    assert [re.sub(r" (<\w+>|\{.*)", "", cell) for cell in first_cells] == list(PER_SUBLINES)


def problems_of(line: str, subline: str) -> list[str]:
    text = (
        f"FLOW: X\n  SCENARIO: Main\n    {line}\n      {subline}\n  SCENARIO: Other\n    THEN z\n"
    )
    _, found = parse(text, TABLE)
    return [p.code for p in found]


def held(line_name: str) -> set[str]:
    if line_name == "RUN":
        return {"RUN"}
    if line_name in ("GO", "RETURN", "FAIL"):
        return set()
    return {"step", line_name}


@pytest.mark.parametrize("subline", sorted(SUBLINES))
@pytest.mark.parametrize("line", sorted(LINES))
def test_every_pairing_of_a_subline_and_a_line(subline: str, line: str) -> None:
    codes = problems_of(LINES[line], SUBLINES[subline])
    if held(line) & SUBLINE_UNDER[subline]:
        assert "S034" not in codes, (line, subline, codes)
    else:
        assert "S034" in codes, (line, subline, codes)


def test_on_under_run_is_only_for_failed() -> None:
    assert problems_of("RUN [Other]", "ON [2]\n        GO to [Other]") == ["S034"]
    assert problems_of("RUN [Other]", "ON [failed]\n        GO to [Other]") == []
    assert problems_of("THEN a", "ON [2]\n        GO to [Other]") == []
