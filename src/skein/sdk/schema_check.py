"""Check a JSON value against the part of JSON Schema that scripted answers need: types,
also in a list, `enum`, `required`, `properties` and `items`. Other keywords are ignored."""

from __future__ import annotations

from typing import Any

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


def mismatch(value: Any, schema: Any, path: str = "answer") -> str | None:
    """Where and why `value` does not match, for example `answer.note: is required`, or None."""
    if not isinstance(schema, dict):
        return None
    wanted = schema.get("type")
    names = [wanted] if isinstance(wanted, str) else list(wanted or [])
    if names and not any(_is(value, name) for name in names):
        article = "an" if names[0][0] in "aeiou" else "a"
        return f"{path}: {value!r} is not {article} {' or '.join(names)}"
    allowed = schema.get("enum")
    if isinstance(allowed, list) and not any(_same(value, item) for item in allowed):
        return f"{path}: {value!r} is not one of {allowed}"
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                return f"{path}.{name}: is required"
        for name, child in schema.get("properties", {}).items():
            if name in value and (found := mismatch(value[name], child, f"{path}.{name}")):
                return found
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            if found := mismatch(item, schema["items"], f"{path}[{index}]"):
                return found
    return None


def _is(value: Any, name: str) -> bool:
    if isinstance(value, bool) and name != "boolean":
        return False
    return isinstance(value, _TYPES.get(name, (object,)))


def _same(value: Any, item: Any) -> bool:
    return type(value) is type(item) and bool(value == item)
