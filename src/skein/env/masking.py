"""The secret set and masking of secret values."""

from __future__ import annotations

import base64
import json
import re
import threading
from collections.abc import Iterable, Iterator
from typing import Any, NamedTuple
from urllib.parse import quote

MASK = "***"
MIN_SECRET_LENGTH = 4
MIN_LINE_LENGTH = 8
JSON_DEPTH = 4
OUTPUT_MASKED = "an output contained a secret value; it was replaced with ***"


# The characters that JSON never escapes: a run of them stands unchanged in every JSON form.
_UNCHANGED = re.compile(r"[ !#-\[\]-~]+")


class _Form(NamedTuple):
    text: str
    body: str  # the text without the backslashes it begins with
    lead: int  # how many those are
    unit: int  # before them, a neighbour in JSON has a multiple of this many
    trail: int  # the backslashes that the next occurrence may share


def _form(text: str, unit: int = 1) -> _Form:
    body = text.lstrip("\\")
    if not body:  # backslashes only
        return _Form(text, text, 0, 1, 0)
    return _Form(text, body, len(text) - len(body), unit, len(body) - len(body.rstrip("\\")))


def _json_forms(value: str) -> dict[str, int]:
    """The value as it stands in JSON nested 0 to `JSON_DEPTH` deep, each level with
    `ensure_ascii` on or off; at most 14 nested forms differ. With each form, 2 to the power
    of its lowest depth: a backslash beside the secret is at least that many in the text."""
    forms = {value: 1}
    if _UNCHANGED.fullmatch(value):  # as most lines of a key: the one form
        return forms
    level = {value}
    # For ASCII without DEL, `ensure_ascii` on and off write the same.
    settings = (True,) if value.isascii() and "\x7f" not in value else (True, False)
    for depth in range(1, JSON_DEPTH + 1):
        level = {json.dumps(text, ensure_ascii=a)[1:-1] for text in level for a in settings}
        for text in level:
            forms.setdefault(text, 2**depth)
    return forms


def _pieces(value: str) -> tuple[str, ...]:
    """Texts of which every JSON form of a value holds one, so that one search, or two,
    can rule all those forms out. `""`, which every text holds, when there is no such text."""
    piece = max(_UNCHANGED.findall(value), key=len, default="")
    if piece:
        return (piece,)
    for char in value:
        if ord(char) > 127:  # as it is, or as its `\\uXXXX`
            return (char, json.dumps(char)[2:7])
    return ("",)


def _side_by_side(text: str) -> int:
    """The most backslashes that stand side by side in a text, found in a few searches."""
    most, too_many = 0, 1
    while "\\" * too_many in text:
        most, too_many = too_many, 2 * too_many
    while too_many - most > 1:
        middle = (most + too_many) // 2
        if "\\" * middle in text:
            most = middle
        else:
            too_many = middle
    return most


def _base64(value: str) -> set[str]:
    """Standard and URL-safe base64 of the UTF-8 bytes, each also without padding."""
    raw = value.encode()
    encoded = (base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode())
    return {form for text in encoded for form in (text, text.rstrip("="))}


def _lines(value: str) -> set[str]:
    """The lines of a secret with newlines that are long enough to look for on their own."""
    if "\n" not in value.strip():
        return set()
    lines = (line.strip() for line in value.splitlines())
    return {line for line in lines if len(line) >= MIN_LINE_LENGTH}


def _other_forms(value: str) -> set[str]:
    """The URL and base64 forms of a secret."""
    return {quote(value, safe=""), *_base64(value)}


def _spans(text: str, form: _Form) -> Iterator[tuple[int, int]]:
    """Where a form stands in a text. The backslashes it begins with are part of the place
    only if those left before them can all belong to a neighbour; if not, they stay."""
    whole, body, lead, unit, trail = form
    at = text.find(body)
    while at != -1:
        start = at - lead
        if lead and (start < 0 or not text.startswith(whole, start)):
            at = text.find(body, at + 1)
            continue
        if lead and unit > 1:
            before = start
            while before >= unit and text.startswith("\\" * unit, before - unit):
                before -= unit
            if before and text[before - 1] == "\\":
                start = at
        yield start, at + len(body)
        at = text.find(body, at + len(body) - trail)


class Masker:
    """Replaces secret values and their encoded forms with `***`.

    Forms of each secret of 4 or more characters: the value; standard, URL-safe and
    unpadded base64 of its UTF-8 bytes; the URL-encoded form; the JSON-escaped forms, for
    JSON nested up to 4 deep. A secret with newlines also masks each of its lines of 8 or
    more characters, as it is and in the same JSON forms, so a multi-line secret printed
    line by line is still found. No line is left out for being a common one.
    """

    def __init__(self, secret_values: Iterable[str]) -> None:
        self._lock = threading.Lock()
        self.secrets: list[str] = []  # the values that have forms
        self.forms: list[str] = []
        self._plain: list[str] = []  # the forms without a backslash
        # Per secret and per long line of one: its `_pieces` and its JSON forms.
        self._groups: dict[str, tuple[tuple[str, ...], list[_Form]]] = {}
        self._others: list[str] = []  # URL and base64 forms: no escapes to line up
        self._extend(secret_values)

    def add(self, value: str) -> None:
        """One more secret, which a driver made while its step runs (docs/10 · Secrets)."""
        self._extend([value])

    def _extend(self, values: Iterable[str]) -> None:
        with self._lock:
            secrets, forms, groups = dict.fromkeys(self.secrets), set(self.forms), {**self._groups}
            plain_others = set(self._others)
            for value in values:
                if len(value) < MIN_SECRET_LENGTH or value in secrets:
                    continue
                secrets[value] = None
                others = _other_forms(value)
                forms |= others
                plain_others |= others
                for part in (value, *_lines(value)):
                    if part in groups:
                        continue
                    nested = _json_forms(part)
                    forms.update(nested)  # `|=` would copy the set for each line
                    json_forms = [_form(text, unit) for text, unit in nested.items()]
                    groups[part] = (_pieces(part), json_forms)
            # New lists: other threads may be masking with the old ones. Longest first.
            self.secrets = list(secrets)
            self.forms = sorted(forms, key=len, reverse=True)
            self._plain = [form for form in self.forms if "\\" not in form]
            self._groups = groups
            self._others = list(plain_others)

    def to_pass_on(self) -> list[str]:
        """What another process gets to build a masker that hides no less: each secret, its
        long lines, and the URL and base64 texts of it, also of it as written once in JSON.
        No JSON form itself: the other masker makes those, and passed on they multiply."""
        texts: set[str] = set()
        for value in self.secrets:
            once = {json.dumps(value, ensure_ascii=a)[1:-1] for a in (True, False)}
            texts |= {value, *_lines(value)}
            for text in {value, *once}:
                texts |= {quote(text, safe=""), *_base64(text)}
        return sorted(texts)

    def __bool__(self) -> bool:
        return bool(self.forms)

    def mask(self, text: str) -> str:
        if "\\" not in text:  # no escapes, so there is nothing to line up
            for form in self._plain:
                text = text.replace(form, MASK)
            return text
        # All places are found in the text as it came, then masked together: replacing one
        # form first would hide from another what stands beside it.
        # Only the forms that are in the text get the slower look at their neighbours.
        there = [_form(other) for other in self._others if other in text]
        run = ""
        for pieces, forms in self._groups.values():
            if pieces[0] in text or (len(pieces) > 1 and pieces[1] in text):
                run = run or "\\" * (_side_by_side(text) + 1)
                there += [f for f in forms if run not in f.text and f.body in text]
        if not there:
            return text
        found = [span for form in there for span in _spans(text, form)]
        if not found:
            return text
        found.sort()
        parts: list[str] = []
        done = 0
        start, end = found[0]
        for next_start, next_end in found[1:]:
            if next_start < end:
                more = text[end:next_end]
                # A quotation mark just after a masked secret closes a text: a secret that
                # ends in one and lies inside a longer one does not take it.
                if next_start == start or '"' not in more or more.strip('\\"'):
                    end = max(end, next_end)
            else:
                parts += (text[done:start], MASK)
                done, start, end = end, next_start, next_end
        parts += (text[done:start], MASK, text[end:])
        return "".join(parts)

    def mask_json(self, obj: Any) -> tuple[Any, bool]:
        """Mask every string in a JSON value, keys included. Reports whether anything changed."""
        if isinstance(obj, str):
            masked = self.mask(obj)
            return masked, masked != obj
        if isinstance(obj, list):
            items = [self.mask_json(item) for item in obj]
            return [item for item, _ in items], any(changed for _, changed in items)
        if isinstance(obj, dict):
            changed = False
            result: dict[Any, Any] = {}
            for key, value in obj.items():
                new_key, key_changed = self.mask_json(key) if isinstance(key, str) else (key, False)
                new_value, value_changed = self.mask_json(value)
                result[new_key] = new_value
                changed = changed or key_changed or value_changed
            return result, changed
        return obj, False
