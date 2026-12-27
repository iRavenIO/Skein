"""`csv_records`: the records of a CSV or TSV file, also when a field holds line breaks."""

from __future__ import annotations

import csv
from collections.abc import Iterable, Iterator
from pathlib import Path


def csv_records(
    path: Path, *, delimiter: str = ",", encoding: str = "utf-8"
) -> Iterator[dict[str, str]]:
    """One dict per record of a CSV or TSV file, keyed by the names in its first record. A
    quoted field may hold line breaks. The file is read as the records are used.

    A UTF-8 byte order mark at the start is removed. Empty lines are skipped. A cell without a
    name is dropped, and a name without a cell is missing from the dict. Raises `ValueError`,
    with the line, for a file that is not valid CSV."""
    if encoding.lower().replace("_", "-") in ("utf-8", "utf8"):
        encoding = "utf-8-sig"
    with Path(path).open(encoding=encoding, newline="") as handle:
        yield from read_records(handle, delimiter, str(path), [])


def read_records(
    lines: Iterable[str], delimiter: str, name: str, header: list[str]
) -> Iterator[dict[str, str]]:
    """The records of CSV text; the names of the first record are put into `header`."""
    reader = csv.reader(lines, delimiter=delimiter, strict=True)
    start = 0
    try:
        for cells in reader:
            if cells and not (len(cells) == 1 and cells[0].isspace()):
                if header:
                    yield dict(zip(header, cells, strict=False))
                else:
                    header.extend(cells)
            start = reader.line_num
    except csv.Error as error:
        raise ValueError(f"{name}, record at line {start + 1}: {error}") from None
