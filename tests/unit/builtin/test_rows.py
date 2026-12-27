"""The built-in steps of outlines (T13.8, T13.9)."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import File
from skein.builtin.rows import (
    BUILTIN_IDS,
    INDEX_ROWS_ID,
    WRITE_REJECTED_ID,
    IndexRows,
    RecordOnce,
    WriteRejected,
    split_field,
)
from skein.rows import read
from skein.sdk.values import Rows
from skein.storage.once import RECORD_ONCE_ID
from skein.worker.values import _row


def ctx(folder: Path) -> Any:
    return SimpleNamespace(workdir=str(folder))


def test_the_ids_are_those_of_docs_20() -> None:
    assert IndexRows.to_def().id == INDEX_ROWS_ID == "skein.builtin.rows:IndexRows"
    assert WriteRejected.to_def().id == WRITE_REJECTED_ID == "skein.builtin.rows:WriteRejected"
    assert BUILTIN_IDS == (INDEX_ROWS_ID, WRITE_REJECTED_ID, RECORD_ONCE_ID)
    assert RecordOnce.to_def().id == RECORD_ONCE_ID == "skein.builtin.rows:RecordOnce"
    assert IndexRows.to_def().pattern == (
        "index the rows of {data:file} with the fields {fields:list}"
    )
    assert WriteRejected.to_def().pattern == "write the rejected passes {records:json}"
    assert IndexRows.to_def().drivers == {} and WriteRejected.to_def().drivers == {}


def test_write_rejected_writes_json_lines(tmp_path: Path) -> None:
    records = [{"pass": 2, "item": 1, "reason": "failed", "message": "no", "step": "x"}]
    result = WriteRejected().run(ctx(tmp_path), records)
    assert result.code == 0
    file = result.outputs["file"]
    assert isinstance(file, File) and file.path == tmp_path / "rejected.jsonl"
    assert [json.loads(x) for x in file.path.read_text().splitlines()] == records


def test_index_rows_checks_the_fields_against_the_header(tmp_path: Path) -> None:
    source = tmp_path / "t.csv"
    source.write_text("a,b\n1,2\n")
    out = tmp_path / "out"
    ok = IndexRows().run(ctx(out), File(source), ["a@f.skein:3", "b"])
    assert ok.code == 0 and isinstance(ok.outputs["rows"], Rows)
    bad = IndexRows().run(ctx(out), File(source), ["a", "c@f.skein:7"])
    assert bad.code == 1
    assert bad.message is not None and "no column c, read at f.skein:7" in bad.message
    assert split_field("a@f.skein:3") == ("a", "f.skein:3")
    assert split_field("a@b") == ("a@b", "")


def test_index_rows_checks_jsonl_by_its_first_record_and_text_has_no_fields(
    tmp_path: Path,
) -> None:
    source = tmp_path / "t.jsonl"
    source.write_text('{"a": 1}\n{"b": 2}\n')
    assert IndexRows().run(ctx(tmp_path / "o1"), File(source), ["a"]).code == 0
    assert IndexRows().run(ctx(tmp_path / "o2"), File(source), ["b"]).code == 1
    text = tmp_path / "t.txt"
    text.write_text("x\ny\n")
    assert IndexRows().run(ctx(tmp_path / "o3"), File(text), []).code == 0


def test_index_rows_reports_a_bad_file(tmp_path: Path) -> None:
    source = tmp_path / "t.csv"
    source.write_text('a,b\n"x\ny,2\n')
    failed = IndexRows().run(ctx(tmp_path / "o"), File(source), [])
    assert failed.code == 1 and failed.message is not None and "line 2" in failed.message


def test_the_worker_reads_one_row_or_one_field(tmp_path: Path) -> None:
    source = tmp_path / "t.csv"
    source.write_text("a,b\n1,2\n3,4\n")
    from skein.rows import index
    from skein.sdk.values import Slice

    found = index(source, tmp_path / "o")
    rows = Rows.from_json({"$type": "Rows", **found})
    assert read(rows, 1, 2) == [{"a": "3", "b": "4"}]
    assert _row(Slice(rows, 1, 2), None) == {"a": "3", "b": "4"}
    assert _row(Slice(rows, 1, 2), "b") == "4"
    with pytest.raises(ValueError, match="no field 'zz'"):
        _row(Slice(rows, 0, 1), "zz")
    with pytest.raises(ValueError, match="pass of one row"):
        _row(Slice(rows, 0, 2), "a")


def test_a_feature_line_cannot_match_a_built_in_step(tmp_path: Path) -> None:
    from skein import Skein
    from tests.support.v021 import project, write

    root = project(tmp_path)
    path = write(root, "  THEN index the rows of data/x.csv with the fields a, b\n")
    problems = Skein(root).plan(path, {}).problems
    assert [p.code for p in problems] == ["P002"]
    path = write(root, "  THEN write the rejected passes {input.x}\n")
    assert [p.code for p in Skein(root).plan(path, {"x": []}).problems] == ["P002"]
