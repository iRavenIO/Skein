"""The built-in steps of outlines: `IndexRows` and `WriteRejected` (docs/20 · The engine
writes no data). A feature line cannot match them; the engine sends them as jobs."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from skein.rows import index, read
from skein.sdk.result import Result
from skein.sdk.step import File, Then
from skein.sdk.values import Rows

INDEX_ROWS_ID = "skein.builtin.rows:IndexRows"
WRITE_REJECTED_ID = "skein.builtin.rows:WriteRejected"
BUILTIN_IDS = (INDEX_ROWS_ID, WRITE_REJECTED_ID)

_AT = re.compile(r"(.+)@([^@]*:\d+)")


def split_field(item: str) -> tuple[str, str]:
    """A field given as `name@feature:line` is the name and where it is read."""
    found = _AT.fullmatch(item)
    return (found.group(1), found.group(2)) if found else (item, "")


class WriteRejected(Then):
    """Write the records of the failed passes of an outline as JSON lines."""

    pattern = "write the rejected passes {records:json}"
    outputs = {"file": File}

    def run(self, ctx: Any, records: list[dict[str, Any]]) -> Result:
        path = Path(ctx.workdir) / "rejected.jsonl"
        with path.open("w", encoding="utf-8") as out:
            for record in records:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
        return Result(0, outputs={"file": File(path)})


class IndexRows(Then):
    """Index a list file once: a copy, an offsets file and the `Rows` that describe them."""

    pattern = "index the rows of {data:file} with the fields {fields:list}"
    outputs = {"rows": Rows}

    def run(self, ctx: Any, data: File, fields: list[str]) -> Result:
        try:
            found = index(data.path, ctx.workdir)
        except ValueError as error:
            return Result.fail(str(error))
        value = Rows.from_json({"$type": "Rows", **found})
        if value.header or value.count:
            known = value.header or _first_keys(found)
            for item in fields:
                name, where = split_field(item)
                if known is not None and name not in known:
                    at = f", read at {where}" if where else ""
                    return Result.fail(f"{data.path} has no column {name}{at}")
        return Result(0, outputs={"rows": value})


def _first_keys(found: dict[str, Any]) -> list[str] | None:
    """The keys of the first record of a JSONL copy, or None when it has no fields to check
    (text rows, or a first record that is not an object)."""
    if found["format"] != "jsonl" or not found["count"]:
        return None
    first = read(found, 0, 1)[0]
    return list(first) if isinstance(first, dict) else None
