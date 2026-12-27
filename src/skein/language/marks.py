"""The marks of `WITH`, `ONCE`, `REQUIRES`, `NEEDS` and `SERVE` (docs/20 · Free text and slots)."""

from __future__ import annotations

import re

from skein.language.errors import TAG_BAD
from skein.language.keywords import SHAPES, parse_marks
from skein.language.references import find_references, parse_reference
from skein.model.binding import Reference
from skein.model.feature import Location, Needs, Once, Requires, Serve, With

MARKS_BAD = "S070"

_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_:.\-/]*")
_PART = re.compile(r'"[^"]*"|\{[^{}]*\}|\[[^\]]*\]')
_MARK = re.compile(r"\[[^\]]*\]")


class BadMarks(ValueError):
    """The line does not have the marks its keyword takes. Holds a code, a message and a hint."""

    def __init__(self, code: str, message: str, hint: str) -> None:
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint


def _bad(keyword: str, message: str) -> BadMarks:
    return BadMarks(MARKS_BAD, message, f"Write {SHAPES[keyword]}.")


def read_with(text: str, at: Location) -> With:
    """`WITH <free text> [binding]`, with one or more bindings."""
    if re.fullmatch(r"\w+ = \w+", text):
        raise BadMarks(
            MARKS_BAD,
            "WITH names a binding in [ ]; the driver is found by its contract",
            f"Write WITH [{text.split(' = ')[1]}]; `skein migrate with` changes a project.",
        )
    names, references, _ = parse_marks(text)
    if not names or references or not all(re.fullmatch(r"[\w-]+", name) for name in names):
        raise _bad("WITH", "a WITH line has the name of a binding in [ ], and no {value}")
    return With(text, tuple(names), at)


def read_once(text: str, at: Location) -> Once:
    """`ONCE <free text>` or `ONCE <free text> {value}`."""
    names, references, _ = parse_marks(text)
    if names or len(references) > 1:
        raise _bad("ONCE", "a ONCE line has one {reference}, or no mark")
    return Once(text, references[0] if references else None, at)


def read_requires(text: str, at: Location) -> Requires:
    """`REQUIRES <free text> [tag] AND <free text> [tag]`."""
    names, references, _ = parse_marks(text)
    # Between two tags there is AND, and it may be followed by free text.
    between = [part.strip() for part in _MARK.split(text)[1:-1]]
    joined = all(part == "AND" or part.startswith("AND ") for part in between)
    if not names or references or not joined:
        raise _bad("REQUIRES", "a REQUIRES line has one [tag], or several joined by AND")
    for name in names:
        if not _TAG.fullmatch(name):
            raise BadMarks(
                TAG_BAD,
                f"{name!r} is not a tag",
                "A tag is one word of letters, digits, _, -, . / and :, as [size:large].",
            )
    return Requires(tuple(dict.fromkeys(names)), at)


def read_needs(text: str, at: Location) -> Needs:
    """`NEEDS {a}` or `NEEDS {a} <words> {b}`."""
    found = [reference for _, reference in find_references(text)]
    names = [reference.path[0] for reference in found]
    plain = all(r.namespace == "ref" and len(r.path) == 1 and not r.optional for r in found)
    if not found or not plain or parse_marks(text)[0]:
        raise _bad("NEEDS", "a NEEDS line has the name of each input in braces, as {item}")
    if len(set(names)) != len(names):
        raise _bad("NEEDS", "a NEEDS line names every input once")
    return Needs(text, tuple(names), at)


def read_call(text: str) -> tuple[tuple[Reference | str, ...], tuple[str, ...]] | None:
    """The values of a `RUN` or `GO` line after its `[scenario]` mark, and the words after
    each. None when a reference stands before the mark, where no value belongs."""
    values: list[Reference | str] = []
    words: list[str] = []
    end, called = 0, False
    for found in _PART.finditer(text):
        mark = found[0]
        if mark[0] == "[":
            called, end = True, found.end()
            continue
        if not called:
            if mark[0] == "{" and parse_reference(mark[1:-1]) is not None:
                return None
            continue
        value = mark[1:-1] if mark[0] == '"' else parse_reference(mark[1:-1])
        if value is None:  # not a reference: free text
            continue
        if values:
            words.append(" ".join(text[end : found.start()].split()))
        values.append(value)
        end = found.end()
    if values:
        words.append(" ".join(text[end:].split()))
    return tuple(values), tuple(words)


def needs_words(needs: Needs) -> tuple[str, ...]:
    """The words after each input of a `NEEDS` sentence, as `read_call` gives those of a call."""
    spans = [span for span, _ in find_references(needs.sentence)]
    ends = [start for start, _ in spans[1:]] + [len(needs.sentence)]
    return tuple(
        " ".join(needs.sentence[span[1] : end].split())
        for span, end in zip(spans, ends, strict=True)
    )


def read_serve(text: str, at: Location) -> Serve:
    """`SERVE <free text> [name]`."""
    names, references, _ = parse_marks(text)
    if len(names) != 1 or references or not re.fullmatch(r"[A-Za-z0-9_]+", names[0]):
        raise _bad("SERVE", "a SERVE line has exactly one [name] of letters, digits and _")
    return Serve(names[0], at)
