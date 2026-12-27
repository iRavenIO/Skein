"""Indexing and reading list files."""

import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from skein.rows import FORMATS, format_of, index, read


def make(tmp_path: Path, name: str, text: str | bytes) -> dict[str, Any]:
    path = tmp_path / "in" / name
    path.parent.mkdir(exist_ok=True)
    if isinstance(text, str):
        path.write_text(text, encoding="utf-8")
    else:
        path.write_bytes(text)
    return index(path, tmp_path / "out")


def test_csv_with_header(tmp_path: Path) -> None:
    rows = make(tmp_path, "t.csv", "id,text\n1,a\n2,b\n")
    assert (rows["count"], rows["format"], rows["header"]) == (2, "jsonl", ["id", "text"])
    assert rows["snapshot"] is True
    assert read(rows, 0, 2) == [{"id": "1", "text": "a"}, {"id": "2", "text": "b"}]
    offsets = Path(rows["index"]).read_bytes()
    assert len(offsets) == 8 * 3 and struct.unpack("<3Q", offsets)[0] == 0


def test_tsv_and_quoted_commas(tmp_path: Path) -> None:
    rows = make(tmp_path, "t.tsv", "a\tb\nx, y\tz\n")
    assert read(rows, 0, 1) == [{"a": "x, y", "b": "z"}]
    rows = make(tmp_path, "q.csv", 'a,b\n"x, y",z\n')
    assert read(rows, 0, 1) == [{"a": "x, y", "b": "z"}]


def test_bom_is_dropped(tmp_path: Path) -> None:
    rows = make(tmp_path, "b.csv", b"\xef\xbb\xbfid,text\n1,a\n")
    assert rows["header"] == ["id", "text"]


def test_an_open_quote_names_the_line(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"m\.csv, record at line 3: "):
        make(tmp_path, "m.csv", 'id,text\n1,a\n2,"two\nlines\n')


def test_jsonl_without_header(tmp_path: Path) -> None:
    rows = make(tmp_path, "j.jsonl", '{"a": 1}\n{"a": 2}\n')
    assert rows["header"] == [] and rows["format"] == "jsonl"
    assert read(rows, 1, 2) == [{"a": 2}]


def test_json_and_yaml_become_jsonl(tmp_path: Path) -> None:
    rows = make(tmp_path, "j.json", '[{"a": 1}, {"a": 2}, 3]')
    assert rows["source"].endswith("j.jsonl") and rows["format"] == "jsonl"
    assert read(rows, 0, 3) == [{"a": 1}, {"a": 2}, 3]
    rows = make(tmp_path, "y.yaml", "- a: 1\n- a: 2\n")
    assert rows["source"].endswith("y.jsonl")
    assert read(rows, 0, 2) == [{"a": 1}, {"a": 2}]


def test_json_object_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="array.*dict"):
        make(tmp_path, "o.json", '{"a": 1}')
    with pytest.raises(ValueError, match="list.*dict"):
        make(tmp_path, "o.yaml", "a: 1\n")


def test_text_rows(tmp_path: Path) -> None:
    rows = make(tmp_path, "t.txt", "one\n\nthree\n")
    assert rows["count"] == 3
    assert read(rows, 0, 3) == ["one", "", "three"]
    assert make(tmp_path, "n.txt", "a\r\nb")["count"] == 2


def test_empty_file(tmp_path: Path) -> None:
    for name in ("e.csv", "e.txt", "e.jsonl"):
        rows = make(tmp_path, name, "")
        assert rows["count"] == 0 and read(rows, 0, 0) == []


def test_read_ranges(tmp_path: Path) -> None:
    rows = make(tmp_path, "r.csv", "n\n" + "".join(f"{k}\n" for k in range(5)))
    assert read(rows, 0, 1) == [{"n": "0"}]
    assert read(rows, 2, 4) == [{"n": "2"}, {"n": "3"}]
    assert read(rows, 4, 5) == [{"n": "4"}]
    assert read(rows, 3, 3) == []
    for bad in ((-1, 1), (3, 2), (0, 6)):
        with pytest.raises(ValueError):
            read(rows, *bad)


def test_read_parses_only_the_range(tmp_path: Path) -> None:
    items = "".join(json.dumps({"k": k}) + "\n" for k in range(10_000))
    rows = make(tmp_path, "big.jsonl", items)
    with mock.patch.object(sys.modules["skein.rows.read"].json, "loads", wraps=json.loads) as loads:
        assert read(rows, 9_999, 10_000) == [{"k": 9_999}]
    assert loads.call_count == 1


def test_format_of() -> None:
    assert FORMATS == ("csv", "tsv", "jsonl", "json", "yaml", "text")
    expected = {"a.csv": "csv", "a.tsv": "tsv", "a.jsonl": "jsonl", "a.json": "json"}
    expected |= {"a.yaml": "yaml", "a.yml": "yaml", "a.txt": "text"}
    for name, kind in expected.items():
        assert format_of(name) == kind
    assert format_of("a.bin") is None and format_of("noext") is None


def _legacy_index(raw: bytes) -> tuple[bytes, bytes, str]:
    """The output of the loading `index` of 0.2.1, kept to prove the streaming one is the same."""
    from skein.rows.formats import split_lines

    lines = [part.encode() for part in split_lines(raw.decode("utf-8-sig"))]
    lines = [line for line in lines if line.strip()]
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    return (
        b"".join(lines),
        struct.pack(f"<{len(offsets)}Q", *offsets),
        hashlib.sha256(raw).hexdigest(),
    )


def test_indexing_a_large_csv_streams(tmp_path: Path) -> None:
    import tracemalloc

    source = tmp_path / "in" / "big.csv"
    source.parent.mkdir()
    with source.open("w", encoding="utf-8", newline="") as handle:
        handle.write("id,text\n")
        for k in range(1_000_000):
            handle.write(f'{k},"row {k}, some text"\n')
    tracemalloc.start()
    try:
        rows = index(source, tmp_path / "out")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert rows["count"] == 1_000_000
    assert peak < 32 * 1024 * 1024, f"peak {peak / 1e6:.0f} MB"
    assert rows["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert rows["header"] == ["id", "text"]
    assert Path(rows["index"]).stat().st_size == 8 * 1_000_001
    assert read(rows, 999_999, 1_000_000) == [{"id": "999999", "text": "row 999999, some text"}]


def test_streaming_matches_loading_for_odd_line_endings(tmp_path: Path) -> None:
    raw = b'\xef\xbb\xbf{"a": 1}\r\n\r\n{"a": 3}\r{"a": 5}\n  \n{"a": 7}'
    rows = make(tmp_path, "o.jsonl", raw)
    data, offsets, digest = _legacy_index(raw)
    assert Path(rows["source"]).read_bytes() == data
    assert Path(rows["index"]).read_bytes() == offsets
    assert rows["sha256"] == digest


def test_csv_with_odd_line_endings(tmp_path: Path) -> None:
    raw = b"\xef\xbb\xbfa,b\r\n1,2\r\n\r\n3,4\r5,6\n  \n7,8"
    rows = make(tmp_path, "o.csv", raw)
    assert [tuple(row.values()) for row in read(rows, 0, rows["count"])] == [
        ("1", "2"),
        ("3", "4"),
        ("5", "6"),
        ("7", "8"),
    ]
    assert rows["sha256"] == hashlib.sha256(raw).hexdigest()


def test_rows_indexed_before_0_4_0_are_still_read(tmp_path: Path) -> None:
    (tmp_path / "t.csv").write_text("1,a\n2,b\n")
    (tmp_path / "t.csv.offsets").write_bytes(struct.pack("<3Q", 0, 4, 8))
    old: dict[str, Any] = {
        "source": str(tmp_path / "t.csv"),
        "index": str(tmp_path / "t.csv.offsets"),
    }
    old |= {"count": 2, "format": "csv", "header": ["id", "text"]}
    assert read(old, 1, 2) == [{"id": "2", "text": "b"}]


def test_a_yaml_value_that_json_has_not_names_the_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="t.yaml: a value cannot be written as JSON"):
        make(tmp_path, "t.yaml", "- 2024-01-01\n")
