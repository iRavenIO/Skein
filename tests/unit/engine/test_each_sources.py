"""OutlineSource: list, rows and bytes; records for resume; building from a value (T11.3)."""

from pathlib import Path
from typing import Any

import pytest

from skein.engine.each import (
    BytesSource,
    ListSource,
    RowsSource,
    SampledSource,
    build_source,
    from_record,
)
from skein.model.binding import Reference
from skein.model.feature import Per
from skein.model.protocols import OutlineSource
from skein.storage.store import DirectoryStore

MB = 1024**2
SOURCE = Reference("input", ("x",))


def per(**fields: Any) -> Per:
    return Per("x", SOURCE, **fields)


def rows(count: int) -> dict[str, Any]:
    return {
        "$type": "Rows",
        "source": "steps/0001-index/files/rows.jsonl",
        "root": "run",
        "index": {"$file": "steps/0001-index/files/rows.offsets", "root": "run"},
        "count": count,
        "format": "jsonl",
        "size": 1,
        "mtime_ns": 1,
        "sha256": "x",
        "header": [],
        "snapshot": True,
    }


def test_rows_pass_slices_with_the_right_bounds() -> None:
    source = RowsSource(rows(2500), 1000)
    assert source.count() == 3
    bounds = [(source.item(k)["start"], source.item(k)["stop"]) for k in range(3)]
    assert bounds == [(0, 1000), (1000, 2000), (2000, 2500)]
    assert source.item(2)["$type"] == "Slice" and source.item(2)["rows"] == rows(2500)
    assert source.to_record() == {"source": "rows", "count": 3, "batch": 1000}


def test_bytes_pass_chunks_and_the_last_is_shorter() -> None:
    file = {"source": "data/big.bin", "root": "project"}
    source = BytesSource(file, 150 * MB, 7, 64 * MB)
    assert source.count() == 3
    last = source.item(2)
    assert (last["start"], last["stop"]) == (128 * MB, 150 * MB)
    assert last["stop"] - last["start"] == 22 * MB
    assert last == {
        "$type": "Chunk",
        "source": "data/big.bin",
        "root": "project",
        "start": 128 * MB,
        "stop": 150 * MB,
        "size": 150 * MB,
        "mtime_ns": 7,
        "snapshot": False,
    }


def test_empty_sources_have_no_passes() -> None:
    assert ListSource([]).count() == 0
    assert RowsSource(rows(0), 10).count() == 0
    assert BytesSource({"source": "x", "root": "run"}, 0, 1, 10).count() == 0


@pytest.mark.parametrize("count", [1, 999, 1000, 1001, 10_000_000])
def test_a_source_does_not_build_its_items(count: int) -> None:
    source = RowsSource(rows(count), 1000)
    assert source.count() == -(-count // 1000)
    assert source.item(source.count() - 1)["stop"] == count
    assert "items" not in vars(source)


def test_records_rebuild_the_same_source() -> None:
    cases: list[tuple[OutlineSource, Any]] = [
        (ListSource(["a", "b"]), ["a", "b"]),
        (RowsSource(rows(2500), 1000), rows(2500)),
        (BytesSource({"source": "data/x", "root": "project"}, 10, 3, 4, True), None),
    ]
    for source, value in cases:
        record = source.to_record()
        again = from_record(record, value)
        assert again.to_record() == record
        assert [again.item(k) for k in range(again.count())] == [
            source.item(k) for k in range(source.count())
        ]


def test_a_record_from_0_1_1_is_a_list() -> None:
    assert from_record({"frame": "root/1.1", "item": 0}, ["a"]).item(0) == "a"


def test_bad_sources() -> None:
    with pytest.raises(ValueError):
        RowsSource({**rows(1), "count": "many"}, 10)
    with pytest.raises(ValueError):
        RowsSource(rows(1), 0)
    with pytest.raises(ValueError):
        BytesSource({"source": "x"}, 10, 1, 0)


def test_build_source_stats_a_file_and_reads_nothing(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "data").mkdir(parents=True)
    big = project / "data/big.bin"
    with big.open("wb") as handle:  # sparse: nothing is written
        handle.truncate(150 * MB)
    store = DirectoryStore(tmp_path / "run")
    source = build_source("data/big.bin", per(chunk=64 * MB), project, store)
    assert isinstance(source, BytesSource)
    assert (source.size, source.mtime_ns) == (150 * MB, big.stat().st_mtime_ns)
    assert source.count() == 3
    run_file = {"$file": "steps/x.bin", "root": "run"}
    (tmp_path / "run/steps").mkdir(parents=True)
    (tmp_path / "run/steps/x.bin").write_bytes(b"12345")
    assert build_source(run_file, per(chunk=2), project, store).count() == 3
    assert isinstance(build_source(["a"], per(), project, store), ListSource)
    assert isinstance(build_source(rows(3), per(batch=2), project, store), RowsSource)


@pytest.mark.parametrize(
    ("value", "outline", "message"),
    [
        ("data/missing.bin", per(chunk=1), "cannot read the size"),
        ("../outside.bin", per(chunk=1), "cannot read the size"),
        ({"$file": "s3://b/k", "root": None}, per(chunk=1), "URIs"),
        ("data/list.csv", per(), "does not fit"),  # a list file is indexed by a job first
    ],
)
def test_build_source_errors(tmp_path: Path, value: Any, outline: Per, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        build_source(value, outline, tmp_path, DirectoryStore(tmp_path / "run"))


def test_rows_default_to_one_row_per_pass() -> None:
    source = build_source(rows(3), per(), Path("."), DirectoryStore(Path(".")))
    assert isinstance(source, RowsSource) and source.count() == 3
    assert (source.item(1)["start"], source.item(1)["stop"]) == (1, 2)


def test_a_sample_is_the_same_items_every_time() -> None:
    inner = ListSource(list(range(100)))
    first, second = SampledSource(inner, 5), SampledSource(ListSource(list(range(100))), 5)
    assert first.count() == 5
    assert [first.item(k) for k in range(5)] == [second.item(k) for k in range(5)]
    assert [first.item(k) for k in range(5)] == sorted(first.item(k) for k in range(5))
    assert [first.index_of(k) for k in range(5)] == [first.item(k) for k in range(5)]
    assert SampledSource(inner, 500).count() == 100
    record = first.to_record()
    assert record == {"source": "list", "count": 5, "sample": 5}
    again = from_record(record, list(range(100)))
    assert [again.item(k) for k in range(5)] == [first.item(k) for k in range(5)]
    with pytest.raises(ValueError):
        SampledSource(inner, 0)
