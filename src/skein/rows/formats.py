"""The formats of list files and how a line of each is parsed."""

from __future__ import annotations

import csv
import re
from pathlib import Path

FORMATS = ("csv", "tsv", "jsonl", "json", "yaml", "text")

_EXTENSIONS = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".jsonl": "jsonl",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".txt": "text",
}


def format_of(path: str | Path) -> str | None:
    """The format of a list file from its extension, or None."""
    return _EXTENSIONS.get(Path(path).suffix.lower())


def delimiter(format: str) -> str:
    return "\t" if format == "tsv" else ","


def split_record(line: str, format: str) -> list[str]:
    """The cells of one CSV or TSV line; `csv.Error` when a quoted field is still open."""
    for cells in csv.reader([line], delimiter=delimiter(format), strict=True):
        return cells
    return []


_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")


def split_lines(text: str) -> list[str]:
    """The lines of `text`, line endings kept; only `\\n`, `\\r\\n` and `\\r` end a line."""
    return _LINE.findall(text)


def strip_ending(line: str) -> str:
    return line.rstrip("\r\n")
