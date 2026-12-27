"""The view of a run: what is done, what goes on now, what waits (docs/11 · The look)."""

import io
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from skein.look.run import INSTEAD, SHOWN, Row, RunView, moment, time_of
from skein.look.screen import Screen
from tests.look.picture import screen_of
from tests.unit.look.support import Terminal, plain, screen

ORDERS = Row(("1", 3), 3, "", "the orders are read")
LETTER = Row(("1/2.1", 14), 14, "Write letters 1", "the letter to {name} is written")
LETTERS = Row(("1", 9), 9, "", "RUN a letter for each customer [Write letters]", runs=True)


def view(width: int = 80, moves: bool = True) -> RunView:
    found = RunView(replace(screen(width), moves=moves))
    found.begin("orders.skein", "1 scenario, 2 steps", [ORDERS, LETTER])
    return found


def seen(one: RunView) -> list[str]:
    """What stands on the screen now, without colour."""
    stream = one.screen.stream
    assert isinstance(stream, io.StringIO)
    return [plain(line).rstrip() for line in screen_of(stream.getvalue())]


def test_the_heading_names_the_flow() -> None:
    assert seen(view()) == ["orders.skein  1 scenario, 2 steps", ""]


def test_a_narrow_heading_goes_on_below() -> None:
    assert seen(view(30)) == ["orders.skein", "1 scenario, 2 steps", ""]


def test_a_line_runs_and_its_end_stands_in_its_place() -> None:
    one = view()
    one.start(ORDERS)
    assert seen(one)[2:] == ["running  line  3  the orders are read"]
    one.end(ORDERS, "ok", 0.42)
    (row,) = seen(one)[2:]
    assert row.startswith("ok       line  3  the orders are read  ")
    assert row.endswith("  0.4 s") and len(row) == 80


def test_the_columns_of_all_rows_stand_under_each_other() -> None:
    one = view(100)
    for row in (ORDERS, LETTER):
        one.start(row)
        one.end(row, "ok", 1)
    first, second = seen(one)[2:]
    assert first.index("the orders") == second.index("the letter to {name}") == 18
    assert "is written  Write letters 1  " in second  # the name does not move the sentence
    assert len(first) == len(second) == 80


@pytest.mark.parametrize(("width", "end"), [(40, 40), (60, 60), (80, 80), (120, 80)])
def test_the_time_ends_at_the_last_column_and_at_80_at_most(width: int, end: int) -> None:
    one = view(width)
    for row, seconds in ((ORDERS, 0.4), (LETTER, 185), (replace(ORDERS, text="a long " * 30), 7)):
        one.end(row, "ok", seconds)
    assert [len(row) for row in seen(one) if row.startswith("ok")] == [end] * 3


def test_the_time_has_one_place_in_every_run_of_a_wide_terminal() -> None:
    for text in ("short", "a sentence of 26 letters.."):
        one = RunView(screen(120))
        one.begin("orders.skein", "1 line", [replace(ORDERS, text=text)])
        one.end(replace(ORDERS, text=text), "ok", 1)
        assert len(seen(one)[2]) == 80


LONG = "a sentence of many words " * 6 + "and its end"


@pytest.mark.parametrize("width", [60, 80, 120])
def test_a_sentence_goes_on_under_itself_and_never_under_the_time(width: int) -> None:
    one = view(width)
    one.end(replace(ORDERS, text=LONG), "ok", 1)
    first, *rest = seen(one)[2:]
    assert first.endswith("   1.0 s") and rest
    assert all(line.startswith(" " * 18) and line[18] != " " for line in rest)
    assert " ".join([first[18:].removesuffix("1.0 s").strip(), *map(str.strip, rest)]) == LONG
    # 7 columns of the time and three free ones before it.
    end = min(width, 80) - 10
    assert all(len(line) <= end for line in rest) and len(first[:end].rstrip()) <= end
    assert first[end:].strip() == "1.0 s"


def test_a_long_time_keeps_its_distance_too() -> None:
    one = view(80)
    one.end(replace(ORDERS, text=LONG), "ok", 3590)
    first, *rest = seen(one)[2:]
    assert first.endswith("   59 min 50 s") and all(len(line) <= 80 - 14 for line in rest)


def test_in_a_narrow_terminal_the_sentence_has_the_lines_below_its_state() -> None:
    one = view(40)
    passes(one, 1)
    one.end(LETTERS, "ok", 2)
    one.end(replace(ORDERS, text="the parcel 10 is on the table"), "ok", 0.4)
    assert seen(one)[2:] == [
        "ok       line  9                   2.0 s",
        "         RUN a letter for each customer",
        "         [Write letters]",
        "ok       line 14                   1.0 s",
        "           the letter to {name}",
        "           is written  Write letters 1",
        "ok       line  3                   0.4 s",
        "         the parcel 10 is on the table",
    ]


@pytest.mark.parametrize(
    ("width", "rows"),
    [
        (80, [f"ok{' ' * 15}the orders are read{' ' * 39}1.0 s"]),
        (40, [f"ok{' ' * 33}1.0 s", "         the orders are read"]),
    ],
)
def test_a_typed_line_has_no_number_and_the_columns_stay(width: int, rows: list[str]) -> None:
    one = view(width)
    one.digits = 1
    one.end(replace(ORDERS, typed=True), "ok", 1)
    assert seen(one)[2:] == rows


def test_the_name_of_the_scenario_is_dim_behind_the_sentence() -> None:
    one = view()
    one.end(LETTER, "ok", 1)
    assert "is written  \x1b[2mWrite letters 1\x1b[0m " in one.screen.stream.getvalue()  # type: ignore[attr-defined]


def states(one: RunView) -> list[str]:
    return [line[:21].rstrip() for line in seen(one)[2:]]


def passes(one: RunView, count: int) -> None:
    """A RUN line starts so many passes, one after the other, and ends."""
    one.start(LETTERS)
    for number in range(1, count + 1):
        row = replace(LETTER, key=(f"1/2.{number}", 14), scenario=f"Write letters {number}")
        one.start(row)
        one.end(row, "ok", 1)


def test_the_run_line_stands_above_its_passes_with_its_own_time() -> None:
    one = view()
    passes(one, 2)
    running = seen(one)[2:]
    assert running[0].startswith("running  line  9  RUN a letter") and len(running) == 3
    one.end(LETTERS, "ok", 3)
    first, *others = seen(one)[2:]
    assert first.startswith("ok       line  9  RUN a letter") and first.endswith(" 3.0 s")
    assert [line.startswith("ok       line 14    the letter to") for line in others] == [True] * 2
    assert {len(line) for line in (first, *others)} == {80}


def test_more_passes_than_the_terminal_has_lines_stand_below_the_running_line() -> None:
    one = view()  # of 24 lines
    passes(one, 60)
    one.end(LETTERS, "ok", 60)
    lines = seen(one)[2:]
    assert lines[0].startswith("running  line  9")
    assert [line[:16] for line in lines[1:-1]] == ["ok       line 14"] * 60
    assert [f"Write letters {n} " in line for n, line in enumerate(lines[1:-1], 1)] == [True] * 60
    assert lines[-1].startswith("ok       line  9") and lines[-1].endswith("1 min 0 s")


def test_the_passes_of_a_line_that_does_not_end_stay() -> None:
    one = view()
    passes(one, 1)
    one.wait(replace(LETTER, key=("1/2.2", 14)), "until 26 December")
    one.close()
    assert states(one) == [
        "         line  9  RUN",
        "ok       line 14    t",
        "",
        "waiting  line 14    t",
        "         until 26 Dec",
    ]


def test_a_line_beside_a_run_line_is_not_under_it() -> None:
    one = view()
    fork = replace(LETTERS, key=("1/9", 9))
    one.start(fork)
    one.start(ORDERS)  # the main flow goes on at the same time
    one.end(ORDERS, "ok", 1)
    assert states(one) == ["ok       line  3  the", "running  line  9  RUN"]


def test_a_kept_line_is_dim_and_has_no_time() -> None:
    one = view()
    one.keep(ORDERS)
    row = "kept     line  3  the orders are read"
    assert seen(one)[2:] == [row] and one.lines == {3}
    assert f"\x1b[2m{row}\x1b[0m" in one.screen.stream.getvalue()  # type: ignore[attr-defined]


def test_a_line_is_counted_once_and_those_of_before_too() -> None:
    one = RunView(screen())
    one.begin("orders.skein", "", [ORDERS, LETTER], before=[5])
    passes(one, 3)
    one.end(LETTERS, "ok", 1)
    assert one.lines == {5, 9, 14}


def test_a_failure_and_what_is_done_instead_are_one_sentence() -> None:
    for before, said in (
        (["try 1 failed: no address"], "try 1 failed: no address, so a person writes it"),
        ([], "failed, so a person writes it"),
    ):
        one = view()
        one.start(ORDERS)
        for text in (*before, f"{INSTEAD}a person writes it"):
            one.note(ORDERS.key, text)
        one.end(ORDERS, "ok", 1)
        assert [line.strip() for line in seen(one)[3:]] == [said]


def test_a_long_note_has_three_lines_at_most_but_a_reason_is_whole() -> None:
    one = view(40)
    one.start(ORDERS)
    one.note(ORDERS.key, "a long note " * 20)
    one.note(ORDERS.key, "try 1 failed: " + "for a long reason " * 10)
    one.end(ORDERS, "ok", 1)
    lines = seen(one)[3:]
    notes = [line for line in lines if "note" in line]
    assert len(notes) == 3 and notes[-1].endswith("…")
    assert " ".join(map(str.strip, lines)).count("for a long reason") == 10


def test_what_a_line_says_stands_under_it() -> None:
    one = view()
    one.start(ORDERS)
    one.start(LETTER)
    one.note(ORDERS.key, "read 3 orders")
    assert [line[:16].rstrip() for line in seen(one)[2:]] == [
        "running  line  3",
        "         read 3",
        "running  line 14",
    ]
    one.end(ORDERS, "ok", 1)
    done, note, running = seen(one)[2:]
    assert done.startswith("ok ") and note == "         read 3 orders"
    assert running == "running  line 14  the letter to {name} is written  Write letters 1"


def test_what_a_line_says_twice_in_a_row_stands_once() -> None:
    one = view()
    one.start(ORDERS)
    for said in ("read 3 orders", "read 3 orders", "wrote 1", "read 3 orders"):
        one.note(ORDERS.key, said)
    one.end(ORDERS, "ok", 1)
    assert [line.strip() for line in seen(one)[3:]] == ["read 3 orders", "wrote 1", "read 3 orders"]


def test_what_belongs_to_no_line_stays_above_what_runs() -> None:
    one = view()
    one.start(ORDERS)
    one.note(None, "service desk: started")
    assert seen(one)[2] == "         service desk: started"
    assert seen(one)[3].startswith("running")


def test_a_line_that_waits_stays_when_the_run_stops() -> None:
    one = view()
    one.start(ORDERS)
    one.start(LETTER)
    one.wait(LETTER, "until 26 December, 10:42 at the latest")
    one.close()
    waiting, until = seen(one)[2:]  # nothing stands above it, so no empty line is added
    assert waiting == "waiting  line 14  the letter to {name} is written  Write letters 1"
    assert until == "         until 26 December, 10:42 at the latest"


@pytest.mark.parametrize("moves", [True, False])
def test_an_empty_line_stands_before_the_line_that_waits(moves: bool) -> None:
    one = view(moves=moves)
    one.end(ORDERS, "ok", 1)
    one.wait(LETTER, "until 26 December, 10:42")
    while_it_waits = [line[:16].rstrip() for line in seen(one)[2:]]
    one.close()
    assert [line[:16].rstrip() for line in seen(one)[2:]] == while_it_waits
    assert while_it_waits == ["ok       line  3", "", "waiting  line 14", "         until 2"]


def test_the_lines_that_wait_stand_below_those_that_run() -> None:
    one = view()
    one.wait(LETTER, "next check in 5 s")
    one.start(ORDERS)
    states = [line[:16].strip() for line in seen(one)[2:]]
    assert states == ["running  line  3", "", "waiting  line 14", "next ch"]
    one.end(ORDERS, "ok", 1)
    one.end(LETTER, "ok", 1)
    assert [line[:16] for line in seen(one)[2:]] == ["ok       line  3", "ok       line 14"]


def test_the_time_at_which_a_line_gives_up_is_not_cut() -> None:
    one = view(40)
    one.end(ORDERS, "ok", 1)
    one.wait(LETTER, "until 26 December 2027, 10:42 at the latest")
    one.close()
    assert seen(one)[-2:] == ["         until 26 December 2027, 10:42", "         at the latest"]


def failed(one: RunView, *notes: str, then: str = "failed: no address") -> list[str]:
    """What stands there when a line with these notes has failed and the run has ended."""
    one.start(ORDERS)
    for note in notes:
        one.note(ORDERS.key, note)
    one.end(ORDERS, "failed", 1)
    one.close(then)
    return [line.strip() for line in seen(one)[3:] if not line.startswith("running")]


@pytest.mark.parametrize("moves", [True, False])
def test_a_reason_that_stands_below_is_not_said_twice(moves: bool) -> None:
    said = "read 3 orders", "try 1 failed: no address"
    assert failed(view(moves=moves), *said)[-1] == "read 3 orders"
    # Nothing follows, or the run failed for another reason: the note stays.
    assert failed(view(moves=moves), *said, then="")[-1] == said[1]
    assert failed(view(moves=moves), *said, then="timeout: 5 s")[-1] == said[1]


def test_each_of_several_tries_stays() -> None:
    said = ["try 1 failed: no address", "try 2 failed: no address"]
    assert failed(view(), *said) == said


def test_a_line_that_failed_keeps_its_reason_when_the_run_goes_on() -> None:
    one = view()
    one.start(ORDERS)
    one.note(ORDERS.key, "try 1 failed: no address")
    one.end(ORDERS, "failed", 1)
    assert seen(one)[2].startswith("failed ") and len(seen(one)) == 4  # it is seen at once
    one.start(LETTER)
    one.end(LETTER, "ok", 1)
    one.close("failed: no address")
    first, reason, second = seen(one)[2:]
    assert first.startswith("failed ") and second.startswith("ok ")
    assert reason == "         try 1 failed: no address"


def test_many_lines_at_once_end_with_their_number() -> None:
    one = view()
    for number in range(SHOWN + 3):
        one.start(replace(ORDERS, key=(str(number), 3)))
    lines = seen(one)[2:]
    assert len(lines) == SHOWN + 1
    assert lines[-1] == "         and 3 more"


@pytest.mark.parametrize("width", [20, 40, 59, 60, 80, 120])
def test_no_line_is_wider_than_the_terminal(width: int) -> None:
    one = view(width)
    one.start(LETTER)
    one.note(LETTER.key, "a long note " * 20)
    one.wait(LETTER, "until 26 December, 10:42 at the latest, and then the line fails")
    one.end(LETTER, "ok", 4000)
    one.result("passed", "2 lines in 1.2 s", ["see it with: skein show 1"])
    lines = seen(one)
    assert "skein show 1" in lines[-1]  # whole, also where it goes past the end
    assert max(len(line) for line in lines if line.strip() != "skein show 1") <= width


def test_a_command_that_the_engine_names_is_not_cut() -> None:
    one = view(40)
    one.note(None, "run 1 goes on; see it with: skein show 20261224-160352-05c8")
    assert seen(one)[2:] == [
        "         run 1 goes on; see it with:",
        "         skein show 20261224-160352-05c8",
    ]


def test_nothing_is_written_over_where_lines_cannot_move() -> None:
    one = view(moves=False)
    one.start(ORDERS)
    one.note(ORDERS.key, "read 3 orders")
    one.end(ORDERS, "ok", 1)
    one.start(LETTER)
    one.wait(LETTER, "next check in 5 s")
    one.wait(LETTER, "next check in 5 s")
    one.close()
    stream = one.screen.stream
    assert isinstance(stream, Terminal)
    assert "\x1b[1A" not in stream.getvalue() and "\x1b[J" not in stream.getvalue()
    states = [line.split()[0] for line in seen(one)[2:] if line and not line.startswith(" ")]
    assert states == ["running", "ok", "running", "waiting"]


def test_colour_in_a_pipe_cuts_nothing() -> None:
    stream = io.StringIO()
    one = RunView(Screen(stream, True, True))
    text = "a long text " * 30
    one.begin("orders.skein", "1 step", [replace(ORDERS, text=text)])
    one.end(replace(ORDERS, text=text), "ok", 1)
    assert text.strip() in plain(stream.getvalue())


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(0, "0.0 s"), (9.94, "9.9 s"), (9.96, "10 s"), (59.6, "1 min 0 s"), (185, "3 min 5 s"),
     (7450, "2 h 4 min")],
)  # fmt: skip
def test_a_time(seconds: float, text: str) -> None:
    assert time_of(seconds) == text


def test_a_moment_is_in_the_time_of_the_reader() -> None:
    now = datetime.now().astimezone()
    here = now.replace(month=12, day=26, hour=10, minute=42)
    assert moment(here.astimezone(UTC)) == "26 December, 10:42"
    assert moment(here.astimezone(UTC), short=True) == "26 Dec 10:42"
    later = (here + timedelta(days=10)).astimezone(UTC)
    assert moment(later) == f"5 January {now.year + 1}, 10:42"


def test_a_long_time_does_not_move_the_column() -> None:
    one = view()
    for seconds in (0.4, 3590, 86000):
        one.end(ORDERS, "ok", seconds)
    rows = seen(one)[2:]
    assert [row.split("  ")[-1].strip() for row in rows] == ["0.4 s", "59 min 50 s", "23 h 53 min"]
    assert len({len(row) for row in rows}) == 1


def test_a_long_name_of_a_scenario_stands_whole_below_the_sentence() -> None:
    one = RunView(screen(80))
    name = "Write all the letters to every customer of the shop"
    long = replace(LETTER, scenario=f"{name} 12")
    one.begin("orders.skein", "", [long])
    one.end(long, "ok", 1)
    first, second, third = seen(one)[2:]
    assert first.startswith("ok       line 14  the letter to {name} is written ")
    assert (second, third) == (f"{' ' * 18}{name.removesuffix(' shop')}", f"{' ' * 18}shop 12")
