"""The secret set and masking of secret values."""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

MASK = "***"
MIN_SECRET_LENGTH = 4
MIN_LINE_LENGTH = 8
JSON_DEPTH = 4
OUTPUT_MASKED = "an output contained a secret value; it was replaced with ***"


def _json_forms(value: str) -> set[str]:
    """The value as it stands in JSON nested 1 to `JSON_DEPTH` deep, each level with
    `ensure_ascii` on or off. Most of the 30 ways give the same text: at most 14 differ."""
    forms: set[str] = set()
    level = {value}
    for _ in range(JSON_DEPTH):
        level = {json.dumps(text, ensure_ascii=a)[1:-1] for text in level for a in (True, False)}
        forms |= level
    return forms


def _forms(value: str) -> set[str]:
    """The texts that show a secret; none for one that is too short to look for."""
    if len(value) < MIN_SECRET_LENGTH:
        return set()
    raw = value.encode()
    forms = {value, quote(value, safe=""), *_json_forms(value)}
    for encoded in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
        text = encoded.decode()
        forms |= {text, text.rstrip("=")}
    if "\n" in value.strip():
        lines = (line.strip() for line in value.splitlines())
        forms |= {line for line in lines if len(line) >= MIN_LINE_LENGTH}
    return forms


class Masker:
    """Replaces secret values and their encoded forms with `***`.

    Forms of each secret of 4 or more characters: the value; standard, URL-safe and
    unpadded base64 of its UTF-8 bytes; the URL-encoded form; the JSON-escaped forms, for
    JSON nested up to 4 deep. A secret with newlines also masks each of its lines of 8 or
    more characters, so a multi-line secret printed line by line is still found.
    """

    def __init__(self, secret_values: Iterable[str]) -> None:
        self._lock = threading.Lock()
        self.forms: list[str] = []
        self._extend(form for value in secret_values for form in _forms(value))

    def add(self, value: str) -> None:
        """One more secret, which a driver made while its step runs (docs/10 · Secrets)."""
        self._extend(_forms(value))

    def _extend(self, forms: Iterable[str]) -> None:
        with self._lock:
            # Longest first, so a form that contains another is replaced whole. A new list: other
            # threads may be masking with the old one.
            self.forms = sorted({*self.forms, *forms}, key=len, reverse=True)

    def __bool__(self) -> bool:
        return bool(self.forms)

    def mask(self, text: str) -> str:
        # Each level of nesting doubles the backslashes. `run` grows until the text does not
        # have that many side by side; a form that has them cannot be in the text, so there
        # is no search for it.
        run = "\\\\"
        while run in text:
            run += run
        for form in self.forms:
            if run not in form:
                text = text.replace(form, MASK)
        return text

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
