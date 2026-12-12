"""The pieces of `skein show` (T14.5): cutting values, passes of frames, rows."""

from __future__ import annotations

from skein.storage.show import LINE_CUT, TABLE_CUT, _cut, _passes, _short


def test_a_table_value_is_cut_at_60_characters() -> None:
    assert _short("x" * 10, TABLE_CUT) == json_text("x" * 10)
    cut = _short("y" * 100, TABLE_CUT)
    assert len(cut) == 60 and cut.endswith("…")


def json_text(text: str) -> str:
    return f'"{text}"'


def test_a_file_shows_its_path_and_rows_their_count() -> None:
    assert _short({"$file": "steps/0001-x/files/a.txt", "root": "run"}, 60) == (
        "steps/0001-x/files/a.txt"
    )
    assert _short({"source": "s.jsonl", "count": 774, "index": {}}, 60) == "774 rows"


def test_a_line_view_value_is_cut_at_64_kib_with_a_note() -> None:
    assert _cut("short", LINE_CUT) == "short"
    long = "z" * (LINE_CUT + 10)
    assert _cut(long, LINE_CUT) == "z" * LINE_CUT + "… (10 bytes more)"


def test_the_passes_of_a_frame_id() -> None:
    assert _passes("root") == ()
    assert _passes("root/2.3") == (3,)
    assert _passes("root/2.1/5.4") == (1, 4)
