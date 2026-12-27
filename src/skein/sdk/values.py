"""Rows, Slice and Chunk: the values of large sources (docs/19), and Folder (docs/05).

They are small values (a reference and a few numbers) that cross every boundary as JSON
with a `"$type"` key. `to_json` and `from_json` use plain strings for paths; the worker
turns them into project- or run-root paths for the context and the job.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from skein.sdk.step import File
from skein.storage.paths import folder_files

SECRET_KEY = "$secret"  # a secret project setting in a job: the variable, not the value
TYPE_KEY = "$type"


def _int(data: dict[str, Any], name: str) -> int:
    value = data[name]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a whole number of 0 or more")
    return value


def _str(data: dict[str, Any], name: str) -> str:
    value = data[name]
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    return value


def _bool(data: dict[str, Any], name: str) -> bool:
    value = data[name]
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _typed(data: object, name: str) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get(TYPE_KEY) != name:
        raise ValueError(f"expected a {name} value with {TYPE_KEY} {name!r}")
    return data


@dataclass(frozen=True)
class Rows:
    """The rows of an indexed list file."""

    source: str  # the data: a snapshot in the run store, the original, or later a URI
    index: File  # offsets file: little-endian uint64, one per row, then the end offset
    count: int
    format: str  # csv, tsv, jsonl or text
    size: int
    mtime_ns: int
    sha256: str
    header: list[str] = field(default_factory=list)
    snapshot: bool = True

    def to_json(self) -> dict[str, Any]:
        return {
            TYPE_KEY: "Rows",
            "source": self.source,
            "index": str(self.index.path),
            "count": self.count,
            "format": self.format,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "sha256": self.sha256,
            "header": list(self.header),
            "snapshot": self.snapshot,
        }

    @classmethod
    def from_json(cls, data: object) -> Rows:
        value = _typed(data, "Rows")
        header = value.get("header", [])
        if not isinstance(header, list) or not all(isinstance(name, str) for name in header):
            raise ValueError("header must be a list of text")
        return cls(
            source=_str(value, "source"),
            index=File(_str(value, "index")),
            count=_int(value, "count"),
            format=_str(value, "format"),
            size=_int(value, "size"),
            mtime_ns=_int(value, "mtime_ns"),
            sha256=_str(value, "sha256"),
            header=list(header),
            snapshot=_bool(value, "snapshot"),
        )


@dataclass(frozen=True)
class Slice:
    """Rows [start, stop) of `rows`."""

    rows: Rows
    start: int
    stop: int

    def to_json(self) -> dict[str, Any]:
        return {
            TYPE_KEY: "Slice",
            "rows": self.rows.to_json(),
            "start": self.start,
            "stop": self.stop,
        }

    @classmethod
    def from_json(cls, data: object) -> Slice:
        value = _typed(data, "Slice")
        return cls(Rows.from_json(value["rows"]), _int(value, "start"), _int(value, "stop"))


@dataclass(frozen=True)
class Chunk:
    """Bytes [start, stop) of `source`."""

    source: str
    start: int
    stop: int
    size: int  # of the whole file, when the RUN line started
    mtime_ns: int
    snapshot: bool  # source is a clone in the run store

    def to_json(self) -> dict[str, Any]:
        return {
            TYPE_KEY: "Chunk",
            "source": self.source,
            "start": self.start,
            "stop": self.stop,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "snapshot": self.snapshot,
        }

    @classmethod
    def from_json(cls, data: object) -> Chunk:
        value = _typed(data, "Chunk")
        return cls(
            source=_str(value, "source"),
            start=_int(value, "start"),
            stop=_int(value, "stop"),
            size=_int(value, "size"),
            mtime_ns=_int(value, "mtime_ns"),
            snapshot=_bool(value, "snapshot"),
        )


@dataclass(frozen=True)
class Folder:
    """A folder and the files in it when the step started."""

    path: Path
    files: tuple[str, ...]  # relative POSIX paths, sorted, without hidden files

    @classmethod
    def at(cls, path: str | Path) -> Folder:
        """The folder at `path` with the files it has now."""
        return cls(Path(path), folder_files(Path(path)))

    def to_json(self) -> dict[str, Any]:
        return {TYPE_KEY: "Folder", "path": str(self.path), "files": list(self.files)}

    @classmethod
    def from_json(cls, data: object) -> Folder:
        value = _typed(data, "Folder")
        files = value["files"]
        if not isinstance(files, list) or not all(isinstance(name, str) for name in files):
            raise ValueError("files must be a list of text")
        return cls(Path(_str(value, "path")), tuple(files))


VALUE_TYPES: dict[str, type[Rows] | type[Slice] | type[Chunk]] = {
    "Rows": Rows,
    "Slice": Slice,
    "Chunk": Chunk,
}
PARAM_TYPES = {"rows": "Rows", "slice": "Slice", "chunk": "Chunk"}


def is_value(data: object, name: str | None = None) -> bool:
    """Whether `data` is the JSON form of one of the three values (of `name`, if given)."""
    if not isinstance(data, dict):
        return False
    found = data.get(TYPE_KEY)
    return found in VALUE_TYPES if name is None else found == name


def is_uri(source: str) -> bool:
    return "://" in source


# The source of an outline (docs/20 · Sources): a list, a Rows value or a file.
SOURCE_SUBLINE_BAD = "S038"  # a batch or chunk sub-line that does not fit the source
SOURCE_NOT_A_LIST_FILE = "S039"  # a path that is no list file, and no IN CHUNKS OF

LIST_FILE_EXTENSIONS = (".csv", ".tsv", ".jsonl", ".json", ".yaml", ".yml", ".txt")


def source_kind(value: object) -> str | None:
    """`list`, `rows` or `file` for a run-time source of `PER`; None for anything else. A
    file is a `File` (`{"$file": …}`) or a path given as text, as for `file` parameters."""
    if isinstance(value, list | tuple):
        return "list"
    if is_value(value, "Rows"):
        return "rows"
    if isinstance(value, str) or (isinstance(value, dict) and "$file" in value):
        return "file"
    return None


def source_problem(
    kind: str, batch: int | None, chunk: int | None, path: str | None = None
) -> tuple[str, str] | None:
    """The problem code and message when the sub-lines of a `PER` line do not fit the kind of
    its source (`list`, `rows` or `file`), or None. `path` is the file's path when it is
    known."""
    if kind == "list" and (batch is not None or chunk is not None):
        word = "IN BATCHES OF" if batch is not None else "IN CHUNKS OF"
        return SOURCE_SUBLINE_BAD, f"{word} does not apply to a PER over a list; remove it"
    if kind == "rows" and chunk is not None:
        return SOURCE_SUBLINE_BAD, "a PER over Rows takes IN BATCHES OF <n>, not IN CHUNKS OF"
    if (
        kind == "file"
        and chunk is None
        and path is not None
        and not path.lower().endswith(LIST_FILE_EXTENSIONS)
    ):
        return (
            SOURCE_NOT_A_LIST_FILE,
            f"{path} is not a list file ({', '.join(LIST_FILE_EXTENSIONS)}); "
            "a PER over other files needs IN CHUNKS OF <size>",
        )
    return None


def is_secret(value: object) -> bool:
    """Whether this is a secret project setting: the variable that holds it."""
    return isinstance(value, dict) and set(value) == {SECRET_KEY}


def secrets_in(value: Any) -> list[str]:
    """The variables of the secret settings inside a config value."""
    if isinstance(value, dict):
        if is_secret(value):
            return [str(value[SECRET_KEY])]
        return [name for item in value.values() for name in secrets_in(item)]
    return []
