"""Apply the keyword table, including And and But."""

from __future__ import annotations

import re
from datetime import timedelta

from skein.language.references import parse_reference
from skein.model.feature import (
    CodeCondition,
    Control,
    Each,
    Fail,
    GoTo,
    OutputCondition,
    Return,
    Run,
)

KeywordTable = dict[str, str]  # keyword -> kind name, e.g. {"Then": "task", "Go to:": "scenario"}

CONTINUATIONS = ("And", "But")
CONTROL_KEYWORDS = ("Go to:", "Run", "Each", "Return", "Fail with")


def match_keyword(text: str, table: KeywordTable) -> tuple[str, str] | None:
    """The keyword a line starts with and the rest of the line. The longest keyword wins."""
    for keyword in sorted([*table, *CONTINUATIONS], key=len, reverse=True):
        if not text.startswith(keyword):
            continue
        rest = text[len(keyword) :]
        if keyword.endswith(":") or not rest or rest[0] == " ":
            return keyword, rest.strip()
    return None


CONTROL_SHAPES = {
    "Go to:": "Write 'Go to: <scenario>'.",
    "Run": "Write 'Run \"<scenario>\"'.",
    "Each": "Write 'Each <x> in {<reference>} run \"<scenario>\"'.",
    "Return": "Write 'Return {<reference>}'.",
    "Fail with": "Write 'Fail with \"<reason>\"'.",
}

_DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|min|h|d)")
_UNITS = {"ms": 0.001, "s": 1, "min": 60, "h": 3600, "d": 86400}
_OUTPUT_COND = re.compile(r"(\w+) (is not|is|<=|>=|<|>|contains) (.+)")
_QUOTED = re.compile(r'"(.+)"')
_EACH = re.compile(r'(\w+) in \{([^{}]*)\} run "(.+)"')
_REF_ONLY = re.compile(r"\{([^{}]*)\}")


def parse_control(keyword: str, rest: str) -> Control | None:
    """The control of a `Go to:`, `Run`, `Each`, `Return` or `Fail with` line."""
    if keyword == "Go to:":
        return GoTo(rest) if rest else None
    if keyword in ("Run", "Fail with"):
        m = _QUOTED.fullmatch(rest)
        if not m:
            return None
        return Run(m.group(1)) if keyword == "Run" else Fail(m.group(1))
    if keyword == "Return":
        m = _REF_ONLY.fullmatch(rest)
        ref = parse_reference(m.group(1)) if m else None
        return Return(ref) if ref else None
    if keyword == "Each":
        m = _EACH.fullmatch(rest)
        source = parse_reference(m.group(2)) if m else None
        return Each(m.group(1), source, m.group(3)) if m and source else None
    return None


def parse_condition(text: str) -> CodeCondition | OutputCondition | None:
    """The condition of a route: a code by number or name, or a test of one output."""
    if re.fullmatch(r"\d+", text):
        return CodeCondition(int(text))
    if re.fullmatch(r"\w+", text):
        return CodeCondition(text)
    m = _OUTPUT_COND.fullmatch(text)
    if not m:
        return None
    return OutputCondition(m.group(1), m.group(2), parse_literal(m.group(3).strip()))


def parse_literal(text: str) -> str | int | float | bool:
    if text in ("true", "false"):
        return text == "true"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    m = _QUOTED.fullmatch(text)
    return m.group(1) if m else text


def parse_duration(text: str) -> timedelta | None:
    """`10 s`, `2h`, `500 ms`, `1.5 min`, `3 d`; None when it is not a duration."""
    m = _DURATION.fullmatch(text.strip())
    if not m:
        return None
    return timedelta(seconds=float(m.group(1)) * _UNITS[m.group(2)])


_SIZE = re.compile(r"(\d+) ?(B|KB|MB|GB)")
_SIZE_UNITS = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}


def parse_size(text: str) -> int | None:
    """`512 KB`, `64 MB`, `1 GB` in bytes (powers of 1024); None when it is not a size."""
    m = _SIZE.fullmatch(text.strip())
    if not m:
        return None
    return int(m.group(1)) * _SIZE_UNITS[m.group(2)]
