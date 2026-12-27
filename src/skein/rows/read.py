"""`read`: rows `start` to `stop - 1`, parsed, by seeking (docs/20 · Indexing)."""

from __future__ import annotations

import json
import struct
from typing import Any

from skein.rows.formats import split_lines, split_record, strip_ending
from skein.sdk.values import Rows


def read(rows: Rows | dict[str, Any], start: int, stop: int) -> list[Any]:
    """The rows of `[start, stop)`: parsed JSON for JSONL (a copy of a CSV or TSV file
    has dicts), text without its line ending for text. Only those rows are parsed."""
    value = rows.to_json() if isinstance(rows, Rows) else rows
    count = int(value["count"])
    if not 0 <= start <= stop <= count:
        raise ValueError(f"rows {start} to {stop} are out of range: the source has {count} rows")
    if start == stop:
        return []
    with open(value["index"], "rb") as offsets:
        offsets.seek(8 * start)
        (first,) = struct.unpack("<Q", offsets.read(8))
        offsets.seek(8 * stop)
        (last,) = struct.unpack("<Q", offsets.read(8))
    with open(value["source"], "rb") as data:
        data.seek(first)
        text = data.read(last - first).decode("utf-8")
    kind = value["format"]
    lines = [strip_ending(line) for line in split_lines(text)]
    if kind in ("csv", "tsv"):  # indexed before 0.4.0, one record per line
        header = list(value.get("header") or [])
        return [dict(zip(header, split_record(line, kind), strict=False)) for line in lines]
    if kind == "text":
        return lines
    return [json.loads(line) for line in lines]
