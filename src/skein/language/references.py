"""Parse {...} references into bindings."""

from __future__ import annotations

import re

from skein.language.errors import REF_BAD_NAME, REF_EMPTY, REF_UNCLOSED, SyntaxProblem, syntax
from skein.model.binding import Reference
from skein.model.feature import Location

RESERVED = ("input", "config", "each", "run", "last")
PLACEHOLDER = "\x00{}\x00"
PLACEHOLDER_RE = re.compile("\x00(\\d+)\x00")
_NAME = re.compile(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*")

Span = tuple[int, int]


def find_references(text: str) -> list[tuple[Span, Reference]]:
    """Every well-formed reference in `text`, with its span including the braces."""
    return [(span, ref) for span, ref, _ in _scan(text) if ref is not None]


_IN_TEXT = re.compile(
    r"\{(\{[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*\??\})\}"
    r"|\{([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*\??)\}"
)


def doc_string_parts(text: str) -> tuple[str | Reference, ...]:
    """The text and the references of a doc string. `{name}` is a reference and `{{name}}`
    is the text `{name}`; any other brace is text, so JSON may stand in a doc string."""
    parts: list[str | Reference] = []
    fixed = ""
    last = 0
    for match in _IN_TEXT.finditer(text):
        reference = parse_reference(match.group(2)) if match.group(2) else None
        fixed += text[last : match.start()]
        last = match.end()
        if reference is None:
            fixed += match.group(1) or match.group(0)
            continue
        parts += [fixed, reference] if fixed else [reference]
        fixed = ""
    fixed += text[last:]
    return (*parts, fixed) if fixed or not parts else tuple(parts)


def check_references(text: str, location: Location | None = None) -> list[SyntaxProblem]:
    """The syntax problems of the references in `text`."""
    loc = location or Location("<string>", 1)
    problems = []
    for (start, _), _, error in _scan(text):
        if error is not None:
            code, message, hint = error
            at = Location(loc.file, loc.line, loc.column + start)
            problems.append(syntax(code, message, at, hint))
    return problems


def split_literal_and_refs(text: str) -> tuple[str, list[Reference]]:
    """`text` with each reference replaced by a placeholder token, and the references in order."""
    refs: list[Reference] = []
    out: list[str] = []
    last = 0
    for (start, end), ref in find_references(text):
        out.append(text[last:start])
        out.append(PLACEHOLDER.format(len(refs)))
        refs.append(ref)
        last = end
    out.append(text[last:])
    return "".join(out), refs


def parse_reference(inner: str) -> Reference | None:
    """Parse the text between the braces, or None when it is not a valid reference."""
    optional = inner.endswith("?")
    name = inner[:-1] if optional else inner
    if not _NAME.fullmatch(name):
        return None
    parts = tuple(name.split("."))
    if parts[0] in RESERVED:
        if len(parts) < 2:
            return None
        return Reference(parts[0], parts[1:], optional)
    return Reference("ref", parts, optional)


_Error = tuple[str, str, str]


def _scan(text: str) -> list[tuple[Span, Reference | None, _Error | None]]:
    found: list[tuple[Span, Reference | None, _Error | None]] = []
    i = 0
    while True:
        start = text.find("{", i)
        if start < 0:
            return found
        end = text.find("}", start + 1)
        nested = text.find("{", start + 1)
        if end < 0 or (0 <= nested < end):
            found.append(
                (
                    (start, start + 1),
                    None,
                    (REF_UNCLOSED, "a { has no matching }", "Close the reference with }."),
                )
            )
            i = start + 1
            continue
        inner = text[start + 1 : end]
        span = (start, end + 1)
        if not inner:
            found.append(
                (span, None, (REF_EMPTY, "{} is empty", "Write a name, such as {input.repo}."))
            )
        else:
            ref = parse_reference(inner)
            error: _Error | None = None
            if ref is None:
                error = (
                    REF_BAD_NAME,
                    f"{{{inner}}} is not a reference",
                    "Use input.<name>, config.<path>, run.<fact>, <line name>.<output>, "
                    "<loop variable> or <loop variable>.<field>, with letters, digits, _ "
                    "and dots only.",
                )
            found.append((span, ref, error))
        i = end + 1
