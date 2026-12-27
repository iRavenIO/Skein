from pathlib import Path

import pytest

from skein.rows import csv_records, index, read

TEXT = 'id,text\n1,one\n2,"two\nlines\r\nand ""more"""\n3,three\n'
WANT = [
    {"id": "1", "text": "one"},
    {"id": "2", "text": 'two\nlines\r\nand "more"'},
    {"id": "3", "text": "three"},
]


def write(folder: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    (folder / name).write_bytes(text.encode(encoding))
    return folder / name


def test_a_field_with_line_breaks(tmp_path: Path) -> None:
    assert list(csv_records(write(tmp_path, "t.csv", TEXT))) == WANT


def test_tsv(tmp_path: Path) -> None:
    path = write(tmp_path, "t.tsv", TEXT.replace(",", "\t"))
    assert list(csv_records(path, delimiter="\t")) == WANT


@pytest.mark.parametrize("encoding", ["utf-8", "UTF8"])
def test_a_byte_order_mark_is_removed(tmp_path: Path, encoding: str) -> None:
    path = write(tmp_path, "t.csv", TEXT, "utf-8-sig")
    assert list(csv_records(path, encoding=encoding)) == WANT


def test_another_encoding(tmp_path: Path) -> None:
    path = write(tmp_path, "t.csv", "name\nJosé\n", "latin-1")
    assert list(csv_records(path, encoding="latin-1")) == [{"name": "José"}]


def test_cells_and_names_that_do_not_match(tmp_path: Path) -> None:
    path = write(tmp_path, "t.csv", "a,b\n1\n1,2,3\n\n   \n4,5\n")
    assert list(csv_records(path)) == [{"a": "1"}, {"a": "1", "b": "2"}, {"a": "4", "b": "5"}]


def test_an_open_quote(tmp_path: Path) -> None:
    path = write(tmp_path, "t.csv", 'a\n1\n"2\n3\n')
    with pytest.raises(ValueError, match=r"t\.csv, record at line 3: "):
        list(csv_records(path))


def test_index_keeps_one_record_per_row(tmp_path: Path) -> None:
    rows = index(write(tmp_path, "t.csv", TEXT), tmp_path / "out")
    assert (rows["count"], rows["format"], rows["header"]) == (3, "jsonl", ["id", "text"])
    assert Path(rows["source"]).name == "t.jsonl"
    assert Path(rows["source"]).read_bytes().count(b"\n") == 3
    assert read(rows, 1, 2) == [WANT[1]]
