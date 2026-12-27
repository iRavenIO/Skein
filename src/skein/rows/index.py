"""`index`: one read of a list file; a copy and an offsets file (docs/20 · Indexing)."""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from skein.rows.formats import FORMATS, delimiter, format_of
from skein.rows.records import read_records

_BLOCK = 1 << 20  # bytes read at a time
_OFFSETS_BLOCK = 1 << 16  # offsets held before they are written
_LINE = re.compile(rb"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")


def index(path: str | Path, out_dir: str | Path, format: str = "") -> dict[str, Any]:
    """Write `out_dir/<name>` (CSV, TSV, JSON and YAML as JSONL, extension `.jsonl`) and
    `out_dir/<name>.offsets`; return the fields of `Rows`.

    A CSV, TSV, JSONL or text file is read once, in binary, line by line: hashed as it is
    read, copied and checked as it goes, its offsets written in blocks. JSON and YAML are
    loaded whole (they are for small files)."""
    source = Path(path)
    kind = format or format_of(source) or ""
    if kind not in FORMATS:
        raise ValueError(
            f"{source}: cannot tell the format of this file; use one of {', '.join(FORMATS)}"
        )
    stat = source.stat()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stored = kind if kind == "text" else "jsonl"
    name = source.name if kind in ("jsonl", "text") else source.stem + ".jsonl"
    digest = hashlib.sha256()
    header: list[str] = []
    with (
        (out / name).open("wb") as data,
        (out / (name + ".offsets")).open("wb") as index_file,
    ):
        pending = [0]
        count = 0
        for line in _source_lines(source, kind, digest, header):
            data.write(line)
            pending.append(data.tell())
            count += 1
            if len(pending) >= _OFFSETS_BLOCK:
                index_file.write(struct.pack(f"<{len(pending)}Q", *pending))
                pending = []
        index_file.write(struct.pack(f"<{len(pending)}Q", *pending))
    return {
        "source": str(out / name),
        "index": str(out / (name + ".offsets")),
        "count": count,
        "format": stored,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "sha256": digest.hexdigest(),
        "header": header,
        "snapshot": True,
    }


class _Hashed(io.RawIOBase):
    """A file whose bytes go into `digest` as they are read."""

    def __init__(self, file: Any, digest: Any) -> None:
        self.file, self.digest = file, digest

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        count: int = self.file.readinto(buffer)
        self.digest.update(memoryview(buffer)[:count])
        return count


def _source_lines(source: Path, kind: str, digest: Any, header: list[str]) -> Iterator[bytes]:
    """The lines to store, each with its line ending. The records of a CSV or TSV file become
    lines of JSON, and the names of its first record go into `header`."""
    if kind in ("json", "yaml"):
        raw = source.read_bytes()
        digest.update(raw)
        yield from _structured_lines(source, raw, kind)
        return
    if kind in ("csv", "tsv"):
        encode = json.JSONEncoder(ensure_ascii=False, check_circular=False).encode
        with source.open("rb", buffering=0) as raw_file:
            buffer = io.BufferedReader(_Hashed(raw_file, digest), _BLOCK)
            text = io.TextIOWrapper(buffer, "utf-8-sig", newline="")
            for record in read_records(text, delimiter(kind), str(source), header):
                yield (encode(record) + "\n").encode()
        return
    for line in _physical_lines(source, digest):
        if kind == "text" or line.strip():
            yield line


def _physical_lines(source: Path, digest: Any) -> Iterator[bytes]:
    """The lines of the file as bytes with their endings (`\\n`, `\\r\\n` or `\\r`), after
    a UTF-8 BOM; the bytes read go into `digest`. Text is validated as UTF-8 line by line."""
    carry = b""
    first = True
    with source.open("rb") as handle:
        while block := handle.read(_BLOCK):
            digest.update(block)
            if first:
                first = False
                block = block.removeprefix(b"\xef\xbb\xbf")
            carry += block
            lines = _LINE.findall(carry)
            # The last piece may be unfinished: no ending yet, or a `\r` that a `\n` may follow.
            carry = lines.pop() if lines and not lines[-1].endswith(b"\n") else b""
            for line in lines:
                line.decode("utf-8")
                yield line
    if carry:
        carry.decode("utf-8")
        yield carry


def _structured_lines(source: Path, raw: bytes, kind: str) -> list[bytes]:
    try:
        data = json.loads(raw.decode("utf-8-sig")) if kind == "json" else yaml.safe_load(raw)
    except (ValueError, yaml.YAMLError) as error:
        raise ValueError(f"{source}: not valid {kind}: {error}") from None
    if not isinstance(data, list):
        want = "an array" if kind == "json" else "a list"
        raise ValueError(f"{source}: expected {want} at the top, found {type(data).__name__}")
    try:
        return [(json.dumps(item) + "\n").encode() for item in data]
    except (TypeError, ValueError) as error:  # YAML has values that JSON has not, such as a date
        raise ValueError(f"{source}: a value cannot be written as JSON: {error}") from None
