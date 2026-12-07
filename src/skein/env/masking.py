"""The secret set and masking of secret values."""

from __future__ import annotations

import base64
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

MASK = "***"
MIN_SECRET_LENGTH = 4
OUTPUT_MASKED = "an output contained a secret value; it was replaced with ***"


class Masker:
    """Replaces secret values, and their base64 and URL-encoded forms, with `***`."""

    def __init__(self, secret_values: Iterable[str]) -> None:
        forms: set[str] = set()
        for value in secret_values:
            if len(value) < MIN_SECRET_LENGTH:
                continue
            forms.add(value)
            forms.add(base64.b64encode(value.encode()).decode())
            forms.add(quote(value, safe=""))
        # Longest first, so a form that contains another is replaced whole.
        self.forms = sorted(forms, key=len, reverse=True)

    def __bool__(self) -> bool:
        return bool(self.forms)

    def mask(self, text: str) -> str:
        for form in self.forms:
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
