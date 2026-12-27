"""Rows, Slice and Chunk: JSON round trips and parameter types (T11.1)."""

from pathlib import Path

import pytest

import skein
from skein.sdk.patterns import TYPES, accepts, compile_pattern, convert_literal, output_type_name
from skein.sdk.step import File
from skein.sdk.values import Chunk, Rows, Slice, is_value

ROWS = Rows(
    source="data/tickets.jsonl",
    index=File("steps/0001-index/files/tickets.offsets"),
    count=2500,
    format="csv",
    size=1234,
    mtime_ns=99,
    sha256="ab" * 32,
    header=["id", "text"],
    snapshot=True,
)


def test_the_values_are_exported_from_skein() -> None:
    assert (skein.Rows, skein.Slice, skein.Chunk) == (Rows, Slice, Chunk)
    assert {"Rows", "Slice", "Chunk"} <= set(skein.__all__)


def test_rows_round_trip() -> None:
    data = ROWS.to_json()
    assert data["$type"] == "Rows"
    assert data["index"] == "steps/0001-index/files/tickets.offsets"
    assert Rows.from_json(data) == ROWS


def test_slice_and_chunk_round_trip() -> None:
    part = Slice(ROWS, 1000, 2000)
    assert part.to_json()["$type"] == "Slice"
    assert Slice.from_json(part.to_json()) == part
    piece = Chunk("talk.mp4", 0, 64, 150, 7, False)
    assert piece.to_json() == {
        "$type": "Chunk",
        "source": "talk.mp4",
        "start": 0,
        "stop": 64,
        "size": 150,
        "mtime_ns": 7,
        "snapshot": False,
    }
    assert Chunk.from_json(piece.to_json()) == piece


def test_the_values_are_frozen() -> None:
    with pytest.raises(AttributeError):
        ROWS.count = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    "data",
    [
        {"$type": "Slice", "rows": ROWS.to_json(), "start": 0, "stop": 1},
        {**ROWS.to_json(), "count": -1},
        {**ROWS.to_json(), "count": True},
        {**ROWS.to_json(), "header": "id"},
        "text",
    ],
)
def test_from_json_rejects_a_wrong_value(data: object) -> None:
    with pytest.raises((ValueError, KeyError)):
        Rows.from_json(data)


def test_is_value() -> None:
    assert is_value(ROWS.to_json())
    assert is_value(ROWS.to_json(), "Rows")
    assert not is_value(ROWS.to_json(), "Chunk")
    assert not is_value({"$file": "x"})
    assert not is_value([1])


def test_the_parameter_types() -> None:
    assert {"rows", "slice", "chunk"} <= TYPES
    pattern = compile_pattern("read {r:rows} and {s:slice} and {c:chunk}")
    assert [(p.name, p.type) for p in pattern.params] == [
        ("r", "rows"),
        ("s", "slice"),
        ("c", "chunk"),
    ]
    assert accepts("rows", Rows) and not accepts("rows", str) and not accepts("rows", File)
    assert accepts("slice", Slice) and not accepts("slice", Rows)
    assert accepts("chunk", Chunk) and not accepts("chunk", dict)


@pytest.mark.parametrize("type_name", ["rows", "slice", "chunk"])
def test_a_literal_cannot_fill_a_value_parameter(type_name: str) -> None:
    with pytest.raises(ValueError, match="only a reference"):
        convert_literal("data.csv", type_name)


def test_rows_is_an_output_type() -> None:
    assert output_type_name(Rows) == "Rows"
    assert output_type_name(list[Rows]) == "list[Rows]"
    with pytest.raises(TypeError):
        output_type_name(Slice)
    with pytest.raises(TypeError):
        output_type_name(Chunk)


def test_index_is_a_file(tmp_path: Path) -> None:
    rows = Rows.from_json({**ROWS.to_json(), "index": str(tmp_path / "x.offsets")})
    assert isinstance(rows.index, File)
    assert rows.index.path == tmp_path / "x.offsets"
