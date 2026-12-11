"""Split feature text into logical lines."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from skein.language.errors import (
    DOC_UNTERMINATED,
    INDENT_ODD,
    INDENT_TAB,
    TABLE_BAD,
    TAG_BAD,
    SyntaxProblem,
    syntax,
)
from skein.model.feature import Location

DOC_FENCE = '"""'
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_ROW_END = re.compile(r"(?<!\\)\|$")


@dataclass(frozen=True)
class RawLine:
    """One logical line: its indentation level, its text, and where it was written."""

    indent: int  # levels of two spaces
    text: str
    location: Location
    kind: Literal["line", "doc", "tags", "table"] = "line"
    tags: tuple[str, ...] = ()
    cells: tuple[str, ...] = ()  # the cells of a table row; () for the other kinds


def lex(text: str, path: str = "<string>") -> tuple[list[RawLine], list[SyntaxProblem]]:
    """Turn feature text into logical lines. Never raises; problems are returned."""
    physical = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: list[RawLine] = []
    problems: list[SyntaxProblem] = []
    i = 0
    while i < len(physical):
        raw = physical[i]
        number = i + 1
        i += 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent(raw, path, number, problems)
        if indent is None:
            if not stripped.startswith(DOC_FENCE):
                continue
            # The indentation is reported, but the fence still opens a doc string, so its
            # body is not lexed as lines and its closing fence does not open another.
            indent = _nearest_level(raw)
        loc = Location(path, number, indent * 2 + 1)
        if stripped.startswith(DOC_FENCE):
            content, i, closed = _doc_string(physical, i, len(raw) - len(raw.lstrip(" \t")))
            if not closed:
                problems.append(
                    syntax(
                        DOC_UNTERMINATED,
                        "the doc string is not closed",
                        loc,
                        'Close it with """ on its own line.',
                    )
                )
            lines.append(RawLine(indent, content, loc, "doc"))
        elif stripped.startswith("@"):
            tags = tuple(stripped.split())
            bad = [t for t in tags if not t.startswith("@") or len(t) == 1]
            if bad:
                problems.append(
                    syntax(
                        TAG_BAD,
                        f"{bad[0]!r} is not a tag",
                        loc,
                        "Every word on a tag line starts with @, for example @needs:gpu.",
                    )
                )
                continue
            lines.append(RawLine(indent, stripped, loc, "tags", tuple(t[1:] for t in tags)))
        elif stripped.startswith("|"):
            if not _ROW_END.search(stripped[1:]):
                problems.append(
                    syntax(
                        TABLE_BAD,
                        "a table row does not end with |",
                        loc,
                        "End every table row with |.",
                    )
                )
                continue
            parts = _CELL_SPLIT.split(stripped)[1:-1]
            cells = tuple(part.strip().replace("\\|", "|") for part in parts)
            lines.append(RawLine(indent, stripped, loc, "table", cells=cells))
        else:
            lines.append(RawLine(indent, stripped, loc))
    return lines, problems


def _nearest_level(raw: str) -> int:
    """The level of a badly indented line, rounded up (a tab counts as two spaces)."""
    lead = raw[: len(raw) - len(raw.lstrip(" \t"))]
    width = len(lead.replace("\t", "  "))
    return (width + 1) // 2


def _indent(raw: str, path: str, number: int, problems: list[SyntaxProblem]) -> int | None:
    lead = raw[: len(raw) - len(raw.lstrip(" \t"))]
    if "\t" in lead:
        problems.append(
            syntax(
                INDENT_TAB,
                "a tab is used for indentation",
                Location(path, number, lead.index("\t") + 1),
                "Indent with two spaces per level.",
            )
        )
        return None
    if len(lead) % 2:
        problems.append(
            syntax(
                INDENT_ODD,
                f"the line is indented by {len(lead)} spaces",
                Location(path, number, len(lead) + 1),
                "Indent with two spaces per level.",
            )
        )
        return None
    return len(lead) // 2


def _doc_string(physical: list[str], start: int, margin: int) -> tuple[str, int, bool]:
    """Read up to the closing fence. Returns the content, the next index, and closed or not."""
    body: list[str] = []
    i = start
    while i < len(physical):
        raw = physical[i]
        i += 1
        if raw.strip() == DOC_FENCE:
            return "\n".join(body), i, True
        lead = len(raw) - len(raw.lstrip(" "))
        body.append(raw[min(lead, margin) :])
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body), i, False
