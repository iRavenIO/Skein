"""Lined-up columns, and the ellipsis at the width of a terminal."""

import pytest

from skein.look import Cell, say, table
from skein.look.screen import columns_of
from tests.unit.look.support import plain, screen

LONG = "a sentence that is much longer than the terminal of the person who reads it here, today"
ROWS: list[list[str | Cell]] = [
    [Cell.state("ok"), "20261224-150423-c8be", LONG],
    [Cell.state("waiting"), "b", "short"],
]


@pytest.mark.parametrize("width", [40, 80, 120])
def test_a_row_fits_the_terminal_and_its_columns_stand_under_each_other(width: int) -> None:
    lines = [plain(line) for line in table(screen(width), ROWS, whole=(0, 1))]
    assert all(columns_of(line) <= width for line in lines)
    assert lines[0].startswith("ok       20261224-150423-c8be  a sen")
    assert lines[1] == "waiting  b                     short"
    assert ("…" in lines[0]) == (width < 120)


def test_nothing_is_cut_without_a_terminal() -> None:
    lines = table(screen(None), ROWS)
    assert lines[0].endswith(LONG) and "…" not in lines[0]


def test_the_colour_does_not_move_a_column() -> None:
    rows: list[list[str | Cell]] = [["x", Cell("one", "ok"), "2"], ["y", "three", "4"]]
    lines = table(screen(80), rows, heads=("a", "b", "c"), indent=2)
    assert "\x1b[32mone\x1b[0m    2" in lines[1]
    assert [plain(line) for line in lines] == ["  a  b      c", "  x  one    2", "  y  three  4"]


def test_the_column_that_a_person_copies_is_cut_last() -> None:
    lines = [plain(x) for x in table(screen(30), [["20261224-150423-c8be", LONG]], whole=(0,))]
    assert lines == ["20261224-150423-c8be  a sente…"]
    lines = [plain(x) for x in table(screen(20), [["20261224-150423-c8be", LONG]], whole=(0,))]
    assert columns_of(lines[0]) <= 20


def test_space_behind_a_value_is_not_worth_an_ellipsis() -> None:
    lines = [plain(x) for x in table(screen(20), [["ok       ", LONG, "2"]])]
    assert lines[0].startswith("ok ") and lines[0].count("…") == 1


def test_no_rows_are_no_lines() -> None:
    assert table(screen(80), []) == []
    assert table(screen(80), [], heads=("a",)) == ["\x1b[2ma\x1b[0m"]


def test_numbers_stand_at_the_right_with_their_head() -> None:
    rows = [["a", "7", "0.4 s"], ["b", "1200", "3 min 5 s"]]
    lines = [plain(x) for x in table(screen(80), rows, ("flow", "calls", "time"), right=(1, 2))]
    assert lines == [
        "flow  calls       time",
        "a         7      0.4 s",
        "b      1200  3 min 5 s",
    ]


def test_a_column_can_be_as_wide_as_in_another_view() -> None:
    lines = [plain(x) for x in table(screen(80), [["ok", "a"]], least={0: 7})]
    assert lines == ["ok       a"]


def test_a_second_line_and_the_end_stand_under_a_wide_state() -> None:
    on = screen(80)
    say("passed", "1 line", ["see it"], screen=on, indent=11)
    text = plain(on.stream.getvalue())  # type: ignore[attr-defined]
    assert text == "passed     1 line\n           see it\n"
    assert plain(on.under("a note", 11)[0]) == "           a note"


@pytest.mark.parametrize("width", [60, 80])
def test_what_a_row_is_about_goes_on_below_itself_and_no_column_is_cut(width: int) -> None:
    lines = table(screen(width), ROWS, wraps=2)
    text = [plain(line) for line in "\n".join(lines).splitlines()]
    assert all(columns_of(line) <= width for line in text) and "…" not in "".join(text)
    begins = len("waiting  20261224-150423-c8be  ")
    assert all(line[:begins].strip() == "" for line in text[1:-1])
    assert " ".join(line[begins:].strip() for line in text[:-1]) == LONG
    assert text[-1] == "waiting  b                     short"


def test_a_column_that_wraps_moves_nothing_where_it_has_room() -> None:
    assert table(screen(160), ROWS, wraps=2) == table(screen(160), ROWS)
    assert table(screen(None), ROWS, wraps=2) == table(screen(None), ROWS)


def test_a_cut_value_keeps_its_dim_labels() -> None:
    value = Cell("total: " + "1234567890" * 4, labels=((0, 6),))
    (line,) = table(screen(30), [["a", value]])
    assert plain(line).startswith("a  total: 12345") and plain(line).endswith("…")
