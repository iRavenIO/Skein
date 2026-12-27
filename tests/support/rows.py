"""Stage 11 test support: large sources without skein-drivers.

`write_rows` writes a JSONL file and its offsets file and returns a `Rows`; `STEPS` holds
test steps that make a `Rows` and read a `Slice` or a `Chunk` with plain file I/O. They
stand in for the `files` driver's `index`, `slice` and `read_range` (docs/19), which are
built in skein-drivers. They live in `tests/`, never in `src/`.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

from skein import File, Rows
from tests.features.support import copy_sample, local_steps


def write_rows(folder: Path, items: list[Any], name: str = "rows.jsonl") -> Rows:
    """Write `items` as JSONL in `folder`, with an offsets file: little-endian uint64, one
    per row, then the end offset."""
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / name
    index = folder / (name + ".offsets")
    offsets = [0]
    with source.open("wb") as data:
        for item in items:
            data.write((json.dumps(item) + "\n").encode())
            offsets.append(data.tell())
    index.write_bytes(struct.pack(f"<{len(offsets)}Q", *offsets))
    stat = source.stat()
    return Rows(
        source=str(source),
        index=File(index),
        count=len(items),
        format="jsonl",
        size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        header=[],
        snapshot=True,
    )


def read_slice(rows: Rows, start: int, stop: int) -> list[Any]:
    """Rows `start` to `stop - 1`, by seeking to the offset of `start`."""
    with rows.index.path.open("rb") as index:
        index.seek(8 * start)
        (first,) = struct.unpack("<Q", index.read(8))
        index.seek(8 * stop)
        (last,) = struct.unpack("<Q", index.read(8))
    with open(rows.source, "rb") as data:
        data.seek(first)
        text = data.read(last - first).decode()
    return [json.loads(line) for line in text.splitlines()]


STEPS = r'''
import hashlib
from pathlib import Path

from skein import Chunk, File, Result, Rows, Slice, then
from tests.support.rows import read_slice, write_rows


@then("index {n:int} test rows", outputs={"rows": Rows})
def index_test_rows(ctx, n):
    """Write n rows into the work directory and return their Rows."""
    rows = write_rows(Path(ctx.workdir), [{"id": k} for k in range(n)])
    return Result(0, outputs={"rows": rows})


@then("use the rows {r:rows}", outputs={"count": int, "source": str, "first": int})
def use_rows(ctx, r):
    """Read the first row of a Rows value."""
    assert isinstance(r, Rows) and isinstance(r.index, File)
    first = read_slice(r, 0, 1)[0]["id"] if r.count else -1
    return Result(0, outputs={"count": r.count, "source": r.source, "first": first})


@then("read the slice {part:slice}", outputs={"ids": list, "start": int, "stop": int})
def read_the_slice(ctx, part):
    """Read the rows of a slice."""
    assert isinstance(part, Slice)
    ids = [row["id"] for row in read_slice(part.rows, part.start, part.stop)]
    return Result(0, outputs={"ids": ids, "start": part.start, "stop": part.stop})


@then("read the chunk {piece:chunk}", outputs={"start": int, "stop": int, "sha256": str})
def read_the_chunk(ctx, piece):
    """Hash the bytes of a chunk."""
    assert isinstance(piece, Chunk)
    with open(piece.source, "rb") as data:
        data.seek(piece.start)
        digest = hashlib.sha256(data.read(piece.stop - piece.start)).hexdigest()
    return Result(0, outputs={"start": piece.start, "stop": piece.stop, "sha256": digest})


@then("take the number {n:int}", outputs={"n": int})
def take_the_number(ctx, n):
    """Return a number."""
    return Result(0, outputs={"n": n})


@then("claim {n:int} rows", outputs={"rows": Rows})
def claim_rows(ctx, n):
    """A Rows value that says it has n rows; its files hold none (nothing reads them)."""
    rows = write_rows(Path(ctx.workdir), [])
    return Result(0, outputs={"rows": Rows(**{**rows.__dict__, "count": n})})


@then("check the slice {part:slice} does not start at {n:int}")
def check_the_slice(ctx, part, n):
    """Fail on the slice that starts at n; count every check."""
    ctx.metrics.add("checks", 1)
    if part.start == n:
        return Result.fail(f"slice {part.start}-{part.stop} is bad")
    return Result(0)


@then("check the chunk {piece:chunk} does not start at {n:int}")
def check_the_chunk(ctx, piece, n):
    """Fail on the chunk that starts at n; count every check."""
    ctx.metrics.add("checks", 1)
    if piece.start == n:
        return Result.fail(f"chunk {piece.start}-{piece.stop} is bad")
    return Result(0)


@then("scribble on {f:file}")
def scribble_on(ctx, f):
    """Overwrite a file with zeros, keeping its size: the source changes."""
    f.path.write_bytes(bytes(len(f.read_bytes())))


@then("make {n:int} KiB of text", outputs={"text": str})
def make_text(ctx, n):
    """Return n KiB of text."""
    return Result(0, outputs={"text": "x" * (1024 * n)})


@then("write {n:int} KiB to a file", outputs={"file": File})
def write_to_a_file(ctx, n):
    """Write n KiB into the work directory and return the File."""
    path = Path(ctx.workdir) / "part.txt"
    path.write_text("x" * (1024 * n))
    return Result(0, outputs={"file": File(path)})


# The steps of the docs/19 examples; skein-steps builds the real ones on the files driver.
@then("index the rows of {f:file}", outputs={"rows": Rows})
def index_rows(ctx, f):
    """Index the lines of a file as rows."""
    lines = f.read_text().splitlines()
    return Result(0, outputs={"rows": write_rows(Path(ctx.workdir), lines)})


@then(
    "classify each row of {part:slice} by {field} as one of {labels:list}",
    outputs={"output": File},
)
def classify_slice(ctx, part, field, labels):
    """Label every row of a slice with the first label."""
    path = Path(ctx.workdir) / f"labels-{part.start}.txt"
    rows = read_slice(part.rows, part.start, part.stop)
    path.write_text("".join(f"{labels[0]}\n" for _ in rows))
    return Result(0, outputs={"output": File(path)})


@then("join the files {parts:files} into {name}", outputs={"output": File})
def join_files(ctx, parts, name):
    """Join files into one, in order."""
    path = Path(ctx.workdir) / name
    path.write_text("".join(part.read_text() for part in parts))
    return Result(0, outputs={"output": File(path)})


@then("hash the chunk {piece:chunk}", outputs={"hash": str})
def hash_chunk(ctx, piece):
    """Hash the bytes of a chunk."""
    with open(piece.source, "rb") as data:
        data.seek(piece.start)
        digest = hashlib.sha256(data.read(piece.stop - piece.start)).hexdigest()
    return Result(0, outputs={"hash": digest})


@then("combine the hashes {hashes:list}", outputs={"hash": str})
def combine_hashes(ctx, hashes):
    """Hash the list of hashes."""
    return Result(0, outputs={"hash": hashlib.sha256("".join(hashes).encode()).hexdigest()})
'''


def large_project(tmp_path: Path) -> Path:
    """A copy of the sample project with the test steps above."""
    root = copy_sample(tmp_path)
    local_steps(root, STEPS)
    (root / "data").mkdir(exist_ok=True)
    (root / "data/tickets.csv").write_text("".join(f"ticket {k}\n" for k in range(5)))
    (root / "data/talk.mp4").write_bytes(bytes(range(256)) * 4)
    return root
