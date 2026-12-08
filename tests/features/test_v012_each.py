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

RETURN_ITEM = """
  Scenario: Pass
    Then take the number 1
    Return {each.x}
"""


def journal(run: Any) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (run.dir / "journal.jsonl").read_text().splitlines()]


def first_calls(run: Any) -> list[dict[str, Any]]:
    return [r for r in journal(run) if r["type"] == "call" and r.get("item") == 0]


def rows_feature(
    root: Path, count: int, batch: int, extra: str = "", passes: str = RETURN_ITEM
) -> Path:
    return feature(
        root,
        f"""
  Scenario: Main
    Then index {count} test rows
    Each x in {{index_test_rows.rows}} run "Pass"
      As: passes
      In batches of {batch}
{extra}"""
        + passes,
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
    (call,) = first_calls(run)
    assert (call["source"], call["count"], call["batch"]) == ("rows", 3, 1000)


def test_a_pass_reads_its_slice(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    passes = (
        "\n  Scenario: Pass\n    Then read the slice {each.x}\n    Return {read_the_slice.ids}\n"
    )
    run = run_feature(rows_feature(root, 5, 2, passes=passes), root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes")["results"] == [[0, 1], [2, 3], [4]]


def big_file(root: Path, size: int, name: str = "data/big.bin") -> None:
    with (root / name).open("wb") as handle:  # sparse
        handle.truncate(size)


def bytes_feature(root: Path, chunk: str, passes: str = RETURN_ITEM, extra: str = "") -> Path:
    return feature(
        root,
        f"""
  Scenario: Main
    Each x in {{input.file}} run "Pass"
      As: passes
      In chunks of {chunk}
{extra}"""
        + passes,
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
    passes = (
        "\n  Scenario: Pass\n    Then read the chunk {each.x}\n    Return {read_the_chunk.sha256}\n"
    )
    run = run_feature(bytes_feature(root, "512 B", passes), {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    expected = [hashlib.sha256(data[k : k + 512]).hexdigest() for k in range(0, len(data), 512)]
    assert run.outputs("passes")["results"] == expected


def test_empty_sources_run_no_pass(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    run = run_feature(rows_feature(root, 0, 10), root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes") == {"results": [], "failed": 0}
    (root / "data/empty.bin").write_bytes(b"")
    run = run_feature(bytes_feature(root, "1 KB"), {"file": "data/empty.bin"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes") == {"results": [], "failed": 0}
    assert run.path == ("Main",)


CHECK_SLICE = """
  Scenario: Pass
    Then check the slice {each.x} does not start at 1000
    Return {each.x.start}
"""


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
    path = rows_feature(root, 2500, 1000, "      Keep going\n", CHECK_SLICE)
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("passes") == {"results": [0, None, 2000], "failed": 1}
    assert run.context is not None and run.context.metrics == {
        "checks": 2
    }  # the failed pass committed nothing


def test_on_fail_over_a_file(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    passes = (
        "\n  Scenario: Pass\n    Then check the chunk {each.x} does not start at 512\n"
        "\n  Scenario: Recover\n    Then take the number 9\n"
    )
    path = bytes_feature(root, "512 B", passes, "      On fail go to: Recover\n")
    run = run_feature(path, {"file": "data/talk.mp4"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Pass", "Pass", "Recover")
    assert run.outputs("take_the_number") == {"n": 9}


def test_loop_caps_count_per_pass(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    passes = """
  Scenario: Pass
    Then take the number 1
      On n is 1 go to: Again, at most 1 times

  Scenario: Again
    Then take the number 2
      As: two
"""
    run = run_feature(rows_feature(root, 30, 10, passes=passes), root=root)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Pass", "Again", "Pass", "Again", "Pass", "Again")


def test_row_60_the_engine_holds_no_rows(tmp_path: Path) -> None:
    """10 rows and 10 000 000 rows, each in batches of 1 000 000: one and ten passes."""

    def peak(count: int) -> int:
        root = large_project(tmp_path / str(count))
        path = feature(
            root,
            f"""
  Scenario: Main
    Then claim {count} rows
    Each x in {{claim_rows.rows}} run "Pass"
      As: passes
      In batches of 1000000

  Scenario: Pass
    Then take the number 1
""",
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
