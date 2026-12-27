"""What a driver call asked and answered, kept for a tracer (docs/17 · Tracing)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import fields, is_dataclass
from pathlib import PurePath
from typing import Any

from skein.sdk.calls import OpenCall
from skein.sdk.driver import map_strings
from skein.storage.store import RunStore
from skein.worker.log import json_safe

FOLDER = "calls"  # beside `calls.jsonl`


def plain(value: Any) -> Any:
    """`value` as JSON: a dataclass as its fields, a path as text, bytes as their number."""
    if is_dataclass(value) and not isinstance(value, type):
        return {item.name: plain(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, dict):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [plain(item) for item in value]
    if isinstance(value, bytes | bytearray):
        return f"<{len(value)} bytes>"
    return str(value) if isinstance(value, PurePath) else json_safe(value)


def size(value: Any) -> int | None:
    """The bytes of an answer: of text and bytes as they are, of anything else as JSON. None
    for a value that has no JSON."""
    if value is None:
        return 0
    if isinstance(value, bytes | bytearray):
        return len(value)
    try:
        value = plain(value)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        return len(text.encode())
    except Exception:  # it holds itself, or cannot be written; a call never fails for this
        return None


def cut(value: Any, limit: int) -> tuple[Any, int | None]:
    """A JSON value, or the start of its text when that has more than `limit` bytes; then also
    its full size."""
    data = (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)).encode()
    if len(data) <= limit:
        return value, None
    return data[:limit].decode(errors="ignore"), len(data)


def write_capture(
    store: RunStore,
    path: str,
    call: OpenCall,
    error: BaseException | None,
    mask: Callable[[str], str],
    limit: int,
) -> None:
    """Write `{"request": …, "answer": …}`; a failed call has `error` in place of `answer`. Each
    is masked first and then cut, so no half of a secret stays; `full_bytes` has the size of what
    was cut."""
    given: dict[str, Any] = {"request": plain(call.request)}
    if error is None:
        given["answer"] = plain(call.answer)
    else:
        given["error"] = str(error)
    data: dict[str, Any] = {}
    sizes: dict[str, int] = {}
    for name, value in given.items():
        data[name], full = cut(map_strings(value, mask), limit)
        if full is not None:
            sizes[name] = full
    if sizes:
        data["full_bytes"] = sizes
    store.write_bytes(path, (json.dumps(data, ensure_ascii=False) + "\n").encode())
