"""The keywords of a flow (docs/20 · Lines), marks, conditions, durations and sizes."""

from __future__ import annotations

import re
from datetime import timedelta

from skein.language.references import find_references
from skein.model.binding import Reference
from skein.model.feature import Condition

KeywordTable = dict[str, str]  # keyword -> kind name, e.g. {"THEN": "task", "GO": "scenario"}

CONTINUATIONS = ("AND", "BUT")
CONTROL_KEYWORDS = ("RUN", "GO", "RETURN", "FAIL")
STRUCTURE_KEYWORDS = ("FLOW:", "BACKGROUND:", "SCENARIO OUTLINE:", "SCENARIO:")
# Keywords of sub-lines. In small letters these are ordinary words (`as`, `on`, `in`, `with`),
# so only a mixed-case spelling (`As`, `On`) is reported as S069.
SOFT_KEYWORDS = (
    "AS",
    "ON",
    "RETRY",
    "TIMEOUT",
    "WITH",
    "PER",
    "IN BATCHES OF",
    "IN CHUNKS OF",
    "IN PARALLEL",
    "AFTER",
    "SAMPLE",
    "STOP ON FAILURE",
    "ALLOW",
    "ONCE",
    "NEEDS",
    "REQUIRES",
    "SERVE",
    "OTHERWISE",
)


def match_keyword(text: str, table: KeywordTable) -> tuple[str, str] | None:
    """The step or control keyword a line starts with, and the rest of the line. Keywords
    are case-sensitive. The longest keyword wins."""
    for keyword in sorted([*table, *CONTINUATIONS], key=len, reverse=True):
        if not text.startswith(keyword):
            continue
        rest = text[len(keyword) :]
        if keyword.endswith(":") or not rest or rest[0] == " ":
            return keyword, rest.strip()
    return None


def match_words(text: str, keywords: tuple[str, ...]) -> tuple[str, str] | None:
    """Like `match_keyword` for a fixed list of keywords (structure and sub-lines)."""
    for keyword in sorted(keywords, key=len, reverse=True):
        if not text.startswith(keyword):
            continue
        rest = text[len(keyword) :]
        if keyword.endswith(":") or not rest or rest[0] == " ":
            return keyword, rest.strip()
    return None


def miscased(text: str, table: KeywordTable, lowercase_is_text: bool = False) -> str | None:
    """The keyword in capitals when `text` starts with it written in other letters
    (`Then`, `then`, `Scenario:`, `Go to:`), else None. A sub-line keyword in small letters,
    or any keyword when `lowercase_is_text`, is an ordinary word."""
    every = [*table, *CONTINUATIONS, *STRUCTURE_KEYWORDS, *SOFT_KEYWORDS]
    for keyword in sorted(every, key=len, reverse=True):
        head = text[: len(keyword)]
        if head.upper() != keyword.upper() or head == keyword:
            continue
        rest = text[len(keyword) :]
        if not (keyword.endswith(":") or not rest or rest[0] in " :"):
            continue
        if head == head.lower() and (lowercase_is_text or keyword in SOFT_KEYWORDS):
            continue
        return keyword
    return None


NAMED_RETURN = "RETURN {a} AS [x] AND {b} AS [y]"
SHAPES = {
    "RUN": "RUN [<scenario>]",
    "GO": "GO to [<scenario>]",
    "ON": "ON … [<condition>]",
    "AS": "AS [<name>]",
    "PER": "PER [<x>] IN {<reference>}",
    "RETURN": "RETURN {<reference>}",
    "FAIL": 'FAIL "<reason>"',
    "AFTER": "AFTER [<scenario>] AND [<scenario>]",
    "WITH": "WITH [<binding>]",
    "ONCE": "ONCE for {<reference>}, or ONCE and free text",
    "REQUIRES": "REQUIRES [<tag>] AND [<tag>]",
    "NEEDS": "NEEDS {<name>}, or a sentence such as NEEDS {<name>} because {<name>}",
    "SERVE": "SERVE [<name>]",
    "OTHERWISE": "OTHERWISE <the sentence of a step>",
}


def parse_marks(text: str) -> tuple[list[str], list[Reference], list[str]]:
    """The marks of a control line or sub-line: the names in `[…]`, the references in `{…}`
    and the texts in `"…"`, each in order. Marks do not nest: what is inside quotes is not
    read for other marks."""
    names: list[str] = []
    quoted: list[str] = []
    spans = dict(find_references(text))
    references: list[Reference] = []
    starts = {span[0]: (span, ref) for span, ref in spans.items()}
    i = 0
    while i < len(text):
        char = text[i]
        if char == '"':
            end = text.find('"', i + 1)
            if end > 0:
                quoted.append(text[i + 1 : end])
                i = end + 1
                continue
        elif char == "[":
            end = text.find("]", i + 1)
            if end > 0:
                names.append(text[i + 1 : end].strip())
                i = end + 1
                continue
        elif char == "{" and i in starts:
            span, ref = starts[i]
            references.append(ref)
            i = span[1]
            continue
        i += 1
    return names, references, quoted


_CAP = re.compile(r"\s*\bAT MOST (\d+) TIMES?\b")


def split_cap(text: str) -> tuple[str, int | None]:
    """The text of a `GO` line without `AT MOST <n> TIMES`, and the cap."""
    found = _CAP.search(text)
    if found is None:
        return text, None
    return text[: found.start()] + text[found.end() :], int(found.group(1))


_QUOTED = re.compile(r'"(.*)"')
_COMPARE = re.compile(r"(\w+) (<=|>=|!=|contains|=|<|>) (.+)")


def parse_literal(text: str) -> str | int | float | bool:
    if text in ("true", "false"):
        return text == "true"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    m = _QUOTED.fullmatch(text)
    return m.group(1) if m else text


def parse_condition(text: str) -> Condition | None:
    """The condition inside `[…]` of an `ON` line (docs/20 · Conditions); None when it does
    not parse."""
    text = text.strip()
    if text == "failed":
        return Condition("failed")
    if re.fullmatch(r"\d+", text):
        return Condition("code", text)
    if re.fullmatch(r"!\w+", text):
        return Condition("false", text[1:])
    if re.fullmatch(r"\w+", text):
        return Condition("true", text)
    m = _COMPARE.fullmatch(text)
    if not m:
        return None
    return Condition("compare", m.group(1), m.group(2), parse_literal(m.group(3).strip()))


DURATION_UNITS = "ms|seconds?|s|minutes?|min|hours?|h|days?|d"
_DURATION = re.compile(rf"(\d+(?:\.\d+)?)\s*({DURATION_UNITS})")
_UNITS = {"ms": 0.001, "s": 1, "min": 60, "h": 3600, "d": 86400}
_WORDS = {"second": "s", "minute": "min", "hour": "h", "day": "d"}


def parse_duration(text: str) -> timedelta | None:
    """`10 s`, `2h`, `500 ms`, `1.5 min`, `3 d`, `5 minutes`; None when it is not a duration."""
    m = _DURATION.fullmatch(text.strip())
    if not m:
        return None
    unit = m.group(2)
    unit = _WORDS.get(unit.removesuffix("s"), unit)
    try:
        return timedelta(seconds=float(m.group(1)) * _UNITS[unit])
    except OverflowError:  # more than a timedelta holds
        return None


_SIZE = re.compile(r"(\d+) ?(B|KB|MB|GB)")
_SIZE_UNITS = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}


def parse_size(text: str) -> int | None:
    """`512 KB`, `64 MB`, `1 GB` in bytes (powers of 1024); None when it is not a size."""
    m = _SIZE.fullmatch(text.strip())
    if not m:
        return None
    return int(m.group(1)) * _SIZE_UNITS[m.group(2)]
