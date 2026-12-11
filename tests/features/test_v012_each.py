"""Stage 11, T11.3: Each over Rows passes slices, Each over a File passes chunks."""

import hashlib
import json
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from skein.storage.store import DirectoryStore
from skein.testing import run_feature
from tests.features.support import feature
from tests.support.rows import large_project

MB = 1024**2

RETURN_ITEM = ("    THEN take the number 1\n    RETURN {x}\n", "")  # the body, the scenarios after


def journal(run: Any) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (run.dir / "journal.jsonl").read_text().splitlines()]


def first_calls(run: Any) -> list[dict[str, Any]]:
    return [r for r in journal(run) if r["type"] == "call" and r.get("item") == 0]


def outline_feature(
    root: Path,
    setup: str,
    source: str,
    per: str,
    passes: tuple[str, str],
    run_subs: str = "",
    stop: bool = True,
) -> Path:
    """A feature that runs the outline Pass over `source`: `setup` lines first, the `PER`
    sub-lines `per`, `STOP ON FAILURE` unless `stop` is false (0.2.0: without Keep going)."""
    body, after = passes
    return feature(
        root,
        f"\n  SCENARIO: Main\n{setup}    RUN [Pass]\n      AS [passes]\n{run_subs}"
        f"  SCENARIO OUTLINE: Pass\n{body}\n    PER [x] IN {{{source}}}\n{per}"
        + ("      STOP ON FAILURE\n" if stop else "")
        + after,
    )


def rows_feature(
    root: Path,
    count: int,
    batch: int,
    stop: bool = True,
    passes: tuple[str, str] = RETURN_ITEM,
) -> Path:
    return outline_feature(
        root,
        f"    THEN index {count} test rows\n",
        "index_test_rows.rows",
        f"      IN BATCHES OF {batch}\n",
        passes,
        stop=stop,
    )


def test_row_60_each_over_rows_passes_slices(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    run = run_feature(rows_feature(root, 2500, 1000), root=root)
    assert run.status == "passed", run.explain()
    results = run.outputs("passes")["results"]
    assert [(s["$type"], s["start"], s["stop"]) for s in results] == [
        ("Slice", 0, 1000),
        ("Slice", 1000, 2000),
        ("Slice", 2000, 2500),
    ]
    assert results[0]["rows"] == run.outputs("index_test_rows")["rows"]
    assert run.outputs("passes")["failed"] == 0
    assert run.outputs("passes")["rejected"] is None
    (call,) = first_calls(run)
    assert (call["source"], call["count"], call["batch"]) == ("rows", 3, 1000)


def test_a_pass_reads_its_slice(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    passes = ("    THEN read the slice {x}\n    RETURN {read_the_slice.ids}\n", "")
    run = run_feature(rows_feature(root, 5, 2, passes=passes), root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes")["results"] == [[0, 1], [2, 3], [4]]


def big_file(root: Path, size: int, name: str = "data/big.bin") -> None:
    with (root / name).open("wb") as handle:  # sparse
        handle.truncate(size)


def bytes_feature(
    root: Path,
    chunk: str,
    passes: tuple[str, str] = RETURN_ITEM,
    run_subs: str = "",
    stop: bool = True,
) -> Path:
    return outline_feature(
        root, "", "input.file", f"      IN CHUNKS OF {chunk}\n", passes, run_subs, stop
    )


def test_row_61_each_over_a_file_passes_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Where the file system clones for free the chunks read a snapshot (T11.4); here not.
    monkeypatch.setattr(DirectoryStore, "clone", lambda self, path, to: None)
    root = large_project(tmp_path)
    big_file(root, 150 * MB)
    run = run_feature(bytes_feature(root, "64 MB"), {"file": "data/big.bin"}, root=root)
    assert run.status == "passed", run.explain()
    results = run.outputs("passes")["results"]
    assert [(c["start"], c["stop"]) for c in results] == [
        (0, 64 * MB),
        (64 * MB, 128 * MB),
        (128 * MB, 150 * MB),
    ]
    assert results[2]["stop"] - results[2]["start"] == 22 * MB
    assert all(c["source"] == "data/big.bin" and c["root"] == "project" for c in results)
    assert all(c["size"] == 150 * MB and c["snapshot"] is False for c in results)
    (call,) = first_calls(run)
    assert (call["source"], call["count"], call["chunk"], call["size"]) == (
        "bytes",
        3,
        64 * MB,
        150 * MB,
    )
    assert call["mtime_ns"] == (root / "data/big.bin").stat().st_mtime_ns


def test_a_pass_reads_its_chunk(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    data = (root / "data/talk.mp4").read_bytes()
    passes = ("    THEN read the chunk {x}\n    RETURN {read_the_chunk.sha256}\n", "")
    run = run_feature(bytes_feature(root, "512 B", passes), {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    expected = [hashlib.sha256(data[k : k + 512]).hexdigest() for k in range(0, len(data), 512)]
    assert run.outputs("passes")["results"] == expected


def test_empty_sources_run_no_pass(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    run = run_feature(rows_feature(root, 0, 10), root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes") == {"results": [], "failed": 0, "rejected": None}
    (root / "data/empty.bin").write_bytes(b"")
    run = run_feature(bytes_feature(root, "1 KB"), {"file": "data/empty.bin"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes") == {"results": [], "failed": 0, "rejected": None}
    assert run.path == ("Main",)


# docs/20 · Loop variables: a field of a Slice is D014, so the start is read by a step.
CHECK_SLICE = (
    "    THEN check the slice {x} does not start at 1000\n"
    "    THEN read the slice {x}\n"
    "    RETURN {read_the_slice.start}\n",
    "",
)


def test_a_failed_slice_fails_the_line_with_its_pass_and_index(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    run = run_feature(rows_feature(root, 2500, 1000, passes=CHECK_SLICE), root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "failed"
    assert run.failure.message == "pass 2, item index 1: slice 1000-2000 is bad"
    assert (
        run.context is not None and run.context.metrics == {}
    )  # as for a list: a failed line commits nothing


def test_keep_going_over_rows(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = rows_feature(root, 2500, 1000, stop=False, passes=CHECK_SLICE)
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    passes = run.outputs("passes")
    assert passes == {"results": [0, None, 2000], "failed": 1, "rejected": passes["rejected"]}
    assert passes["rejected"]["root"] == "run"
    assert passes["rejected"]["$file"].endswith("/files/rejected.jsonl")
    assert passes["rejected"] is not None
    assert run.context is not None and run.context.metrics == {
        "checks": 2
    }  # the failed pass committed nothing


def test_on_fail_over_a_file(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    passes = (
        "    THEN check the chunk {x} does not start at 512\n",
        "\n  SCENARIO: Recover\n    THEN take the number 9\n",
    )
    path = bytes_feature(root, "512 B", passes, "      ON [failed]\n        GO to [Recover]\n")
    run = run_feature(path, {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Pass", "Pass", "Recover")
    assert run.outputs("recover.take_the_number") == {"n": 9}


def test_loop_caps_count_per_pass(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    passes = (
        "    THEN take the number 1\n      ON [n = 1]\n        GO to [Again] AT MOST 1 TIMES\n",
        "\n  SCENARIO: Again\n    THEN take the number 2\n      AS [two]\n",
    )
    run = run_feature(rows_feature(root, 30, 10, passes=passes), root=root)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Pass", "Again", "Pass", "Again", "Pass", "Again")


def test_row_60_the_engine_holds_no_rows(tmp_path: Path) -> None:
    """10 rows and 10 000 000 rows, each in batches of 1 000 000: one and ten passes."""

    def peak(count: int) -> int:
        root = large_project(tmp_path / str(count))
        path = outline_feature(
            root,
            f"    THEN claim {count} rows\n",
            "claim_rows.rows",
            "      IN BATCHES OF 1000000\n",
            ("    THEN take the number 1\n", ""),
            stop=False,
        )
        tracemalloc.start()
        run = run_feature(path, root=root)
        _, top = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert run.status == "passed", run.explain()
        assert len(run.outputs("passes")["results"]) == (1 if count == 10 else 10)
        return top

    small, large = peak(10), peak(10_000_000)
    # A list of ten million items would be hundreds of megabytes; slices are computed.
    assert large - small < 4 * MB, (small, large)
