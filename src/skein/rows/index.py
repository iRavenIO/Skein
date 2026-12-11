"""`index`: one read of a list file; a copy and an offsets file (docs/20 · Indexing)."""

from __future__ import annotations

import csv
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import yaml

from skein.rows.formats import FORMATS, format_of, split_lines, split_record


def index(path: str | Path, out_dir: str | Path, format: str = "") -> dict[str, Any]:
    """Write `out_dir/<name>` (JSON and YAML as JSONL, extension `.jsonl`) and
    `out_dir/<name>.offsets`; return the fields of `Rows`."""
    source = Path(path)
    kind = format or format_of(source) or ""
    if kind not in FORMATS:
        raise ValueError(
            f"{source}: cannot tell the format of this file; use one of {', '.join(FORMATS)}"
        )
    raw = source.read_bytes()
    stat = source.stat()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stored = "jsonl" if kind in ("json", "yaml") else kind
    name = source.name if stored == kind else source.stem + ".jsonl"
    header: list[str] = []
    if kind in ("json", "yaml"):
        lines = _structured_lines(source, raw, kind)
    else:
        lines = _lines(source, raw, kind)
        if kind in ("csv", "tsv"):
            header, lines = _header(source, lines, kind)
    offsets = [0]
    with (out / name).open("wb") as data:
        for line in lines:
            data.write(line)
            offsets.append(data.tell())
    (out / (name + ".offsets")).write_bytes(struct.pack(f"<{len(offsets)}Q", *offsets))
    count = len(offsets) - 1
    return {
        "source": str(out / name),
        "index": str(out / (name + ".offsets")),
        "count": count,
        "format": stored,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "header": header,
        "snapshot": True,
    }


def _lines(source: Path, raw: bytes, kind: str) -> list[bytes]:
    """The physical lines of the file, each with its line ending, as UTF-8 bytes."""
    text = raw.decode("utf-8-sig")
    lines = [part.encode() for part in split_lines(text)]
    if kind != "text":
        lines = [line for line in lines if line.strip()]
    return lines


def _header(source: Path, lines: list[bytes], kind: str) -> tuple[list[str], list[bytes]]:
    """Check every record is on one line (counting lines while reading)."""
    for number, line in enumerate(lines, start=1):
        try:
            cells = split_record(line.decode(), kind)
        except csv.Error:
            raise ValueError(
                f"{source}, line {number}: a record spans more than one line; "
                "put each record on one line"
            ) from None
        if number == 1:
            header = cells
    return (header, lines[1:]) if lines else ([], [])


def _structured_lines(source: Path, raw: bytes, kind: str) -> list[bytes]:
    try:
        data = json.loads(raw.decode("utf-8-sig")) if kind == "json" else yaml.safe_load(raw)
    except (ValueError, yaml.YAMLError) as error:
        raise ValueError(f"{source}: not valid {kind}: {error}") from None
    if not isinstance(data, list):
        want = "an array" if kind == "json" else "a list"
        raise ValueError(f"{source}: expected {want} at the top, found {type(data).__name__}")
    return [(json.dumps(item) + "\n").encode() for item in data]
