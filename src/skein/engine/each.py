"""The sources of an outline: a list, the rows of a `Rows` value, the bytes of a file.

A source holds only small values (docs/19, rules 3 and 4): a list source keeps its list,
a rows source the `Rows` value and the batch, a bytes source the path, its size and
modification time and the chunk size. `item(k)` computes the k-th pass's value; no source
builds a list of its items, and none reads data.

Values are kept in their JSON form, as the context and the job hold them.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from skein.model.feature import Per
from skein.model.protocols import OutlineSource
from skein.sdk.values import source_kind
from skein.storage.store import DirectoryStore, RunStore


class ListSource:
    kind = "list"

    def __init__(self, items: list[Any] | tuple[Any, ...]) -> None:
        self.items = list(items)

    def count(self) -> int:
        return len(self.items)

    def item(self, k: int) -> Any:
        return self.items[k]

    def index_of(self, k: int) -> int:
        return k

    def to_record(self) -> dict[str, Any]:
        return {"source": "list", "count": self.count()}


class RowsSource:
    """Slices `[k*batch, min((k+1)*batch, count))` of a `Rows` value."""

    kind = "rows"

    def __init__(self, rows: dict[str, Any], batch: int) -> None:
        count = rows.get("count")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError("the Rows value of this PER line has no valid count")
        if batch < 1:
            raise ValueError("IN BATCHES OF needs a number of 1 or more")
        self.rows, self.batch = rows, batch

    def count(self) -> int:
        return -(-int(self.rows["count"]) // self.batch)

    def item(self, k: int) -> dict[str, Any]:
        start = k * self.batch
        stop = min(start + self.batch, int(self.rows["count"]))
        return {"$type": "Slice", "rows": self.rows, "start": start, "stop": stop}

    def index_of(self, k: int) -> int:
        return k

    def to_record(self) -> dict[str, Any]:
        return {"source": "rows", "count": self.count(), "batch": self.batch}


class BytesSource:
    """Chunks of bytes `[k*chunk, min((k+1)*chunk, size))` of a file."""

    kind = "bytes"

    def __init__(
        self,
        source: dict[str, Any],  # {"source": path, "root": "run" | "project"}
        size: int,
        mtime_ns: int,
        chunk: int,
        snapshot: bool = False,
    ) -> None:
        if chunk < 1:
            raise ValueError("IN CHUNKS OF needs a size above 0")
        self.source, self.size, self.mtime_ns = source, size, mtime_ns
        self.chunk, self.snapshot = chunk, snapshot

    def count(self) -> int:
        return -(-self.size // self.chunk)

    def item(self, k: int) -> dict[str, Any]:
        start = k * self.chunk
        return {
            "$type": "Chunk",
            **self.source,
            "start": start,
            "stop": min(start + self.chunk, self.size),
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "snapshot": self.snapshot,
        }

    def index_of(self, k: int) -> int:
        return k

    def to_record(self) -> dict[str, Any]:
        return {
            "source": "bytes",
            "count": self.count(),
            "chunk": self.chunk,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "snapshot": self.snapshot,
            "path": self.source["source"],
            "root": self.source.get("root"),
        }


class SampledSource:
    """`n` items of `inner`, always the same ones: `sorted(random.Random(0).sample(...))`."""

    def __init__(self, inner: OutlineSource, n: int) -> None:
        if n < 1:
            raise ValueError("SAMPLE needs a number of 1 or more")
        self.inner, self.n = inner, n
        self.kind = inner.kind
        total = inner.count()
        self.indices = sorted(random.Random(0).sample(range(total), min(n, total)))

    def count(self) -> int:
        return len(self.indices)

    def item(self, k: int) -> Any:
        return self.inner.item(self.indices[k])

    def index_of(self, k: int) -> int:
        return self.indices[k]

    def to_record(self) -> dict[str, Any]:
        return {**self.inner.to_record(), "count": self.count(), "sample": self.n}


def from_record(record: dict[str, Any], value: Any) -> OutlineSource:
    """Rebuild a source from the first `call` record of its line and the context value of
    the line's source."""
    kind = record.get("source", "list")
    inner: OutlineSource
    if kind == "rows":
        inner = RowsSource(value, int(record["batch"]))
    elif kind == "bytes":
        source = {"source": record["path"]}
        if record.get("root") is not None:
            source["root"] = record["root"]
        inner = BytesSource(
            source,
            int(record["size"]),
            int(record["mtime_ns"]),
            int(record["chunk"]),
            bool(record.get("snapshot", False)),
        )
    else:
        if not isinstance(value, list | tuple):
            raise ValueError(f"PER needs a list, not {type(value).__name__}")
        inner = ListSource(value)
    if record.get("sample") is not None:
        # The record's count is that of the sample; the inner source has all its items.
        return SampledSource(inner, int(record["sample"]))
    return inner


def build_source(
    value: Any,
    per: Per,
    project_root: Path,
    store: RunStore,
    snapshot_dir: str | None = None,
    sample: int | None = None,
) -> OutlineSource:
    """The source of a `PER` line from its resolved value: a list, a `Rows` value (indexed
    already) or a file to cut into chunks. A file is only `stat`-ed, and cloned into
    `snapshot_dir` of the run store where a clone is free (docs/19, rule 5)."""
    kind = source_kind(value)
    source: OutlineSource
    if kind == "list":
        source = ListSource(value)
    elif kind == "rows":
        source = RowsSource(value, per.batch or 1)
    elif kind == "file" and per.chunk is not None:
        source = _bytes_source(value, per.chunk, project_root, store, snapshot_dir)
    else:
        raise ValueError("the source of this PER line does not fit its sub-lines")
    return SampledSource(source, sample) if sample is not None else source


def _bytes_source(
    value: Any, chunk: int, project_root: Path, store: RunStore, snapshot_dir: str | None
) -> BytesSource:
    source = (
        {"source": value, "root": "project"}
        if isinstance(value, str)
        else {"source": value["$file"], "root": value.get("root")}
    )
    path = local_path(source, project_root, store)
    try:
        stat = path.stat()
    except OSError as error:
        raise ValueError(f"cannot read the size of {source['source']}: {error}") from None
    size, snapshot = stat.st_size, False
    cloned = store.clone(path, f"{snapshot_dir}/{path.name}") if snapshot_dir else None
    if cloned is not None:
        local = store.local_path(cloned)
        source, snapshot = {"source": cloned, "root": "run"}, True
        size = local.stat().st_size if local is not None else size
    return BytesSource(source, size, stat.st_mtime_ns, chunk, snapshot)


def local_path(source: dict[str, Any], project_root: Path, store: RunStore) -> Path:
    """Where a file source is on this machine: under the project or in the run store."""
    root = source.get("root")
    path = (
        DirectoryStore(project_root).local_path(source["source"])
        if root == "project"
        else store.local_path(source["source"])
        if root == "run"
        else None
    )
    if path is None:
        raise ValueError(f"{source['source']} is not a local file; URIs come with S3")
    return path
