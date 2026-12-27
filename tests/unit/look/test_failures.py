"""A failure in three lines, and the words of each code."""

import re
from pathlib import Path
from typing import Any

import pytest

from skein.look import failure, problem
from skein.look.codes import CODES
from skein.model.feature import Location
from skein.model.plan import Problem
from tests.unit.look.support import plain, screen

SOURCE = Path(__file__).parents[3] / "src/skein"
WHAT = "no THEN step matches 'the letter for ann is written'"
HINT = "Closest patterns: the letter to {name} is written"


def written(found: Problem, width: int | None, word: str = "failed") -> list[str]:
    on = screen(width)
    problem(found, word, on)
    return on.stream.getvalue().splitlines()  # type: ignore[attr-defined, no-any-return]


def test_without_a_terminal_the_first_line_begins_as_it_always_did() -> None:
    found = Problem("P002", WHAT, Location("/x/a.skein", 3, 5), HINT)
    assert written(found, None) == [
        f"/x/a.skein:3:5: {WHAT} (P002)",
        "  Each step line is the sentence of one step.",
        f"  {HINT}",
    ]
    assert written(Problem("R001", "no run 'a'"), None)[0] == "<project>:1:1: no run 'a' (R001)"


def test_in_a_terminal_the_state_stands_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    place = Location(str(tmp_path / "flows/a.skein"), 3, 5)
    lines = written(Problem("P002", WHAT, place, HINT), 120)
    # The text begins in the column in which a run shows its lines, for every state.
    first = "\x1b[31mfailed\x1b[0m   \x1b[1mflows/a.skein:3:5\x1b[0m  \x1b[2mP002\x1b[0m  "
    assert lines[0] == first.rstrip()
    # A text ends at column 80. What to do comes before the reason: plain parts, then the dim one.
    assert lines[1:] == [
        f"         {WHAT}",
        "         Closest patterns:",
        "           the letter to {name} is written",
        "         \x1b[2mEach step line is the sentence of one step.\x1b[0m",
    ]
    assert plain(written(Problem("R001", "no run 'a'"), 80)[0]) == "failed   R001  no run 'a'"
    assert plain(written(Problem("C003", "x"), 80, "warning")[0]) == "warning  C003  x"


def test_a_failure_below_its_result_begins_with_the_place() -> None:
    on = screen(80)
    failure("no address", "Why.", "Look again.", place="a.skein:3:3", word="", screen=on)
    first = on.stream.getvalue().splitlines()[0]  # type: ignore[attr-defined]
    assert first == "         \x1b[1ma.skein:3:3\x1b[0m  no address"


@pytest.mark.parametrize("width", [40, 80])
def test_a_failure_is_never_cut(width: int) -> None:
    lines = [plain(x) for x in written(Problem("P002", WHAT, Location("a.skein", 3), HINT), width)]
    assert " ".join(" ".join(lines).split()) == (
        f"failed a.skein:3:1 P002 {WHAT} {HINT} {CODES['P002'][0]}"
    )
    assert all(len(line) <= width for line in lines)


def test_a_message_without_room_begins_below_the_place() -> None:
    lines = [plain(x) for x in written(Problem("P002", WHAT, Location("a.skein", 3, 5), HINT), 60)]
    assert lines[:3] == [
        "failed   a.skein:3:5  P002",
        "         no THEN step matches 'the letter for ann",
        "         is written'",
    ]


def test_a_long_place_is_bold_in_each_of_its_lines() -> None:
    place = "flows/letters-to-every-customer-of-the-shop.skein"
    lines = written(Problem("P002", WHAT, Location(place, 3, 5)), 40)
    assert plain(lines[0]) == "failed   flows/letters-to-every-"
    assert lines[1].startswith("         \x1b[1mcustomer-of-")
    assert "\x1b[2mP002\x1b[0m" in "".join(lines)


def test_each_closest_pattern_stands_on_its_own_line() -> None:
    patterns = ["the letter to {name} is written", "the total of {count} orders is made"]
    found = Problem(
        "P002", "no step", Location("a.skein", 3), "Closest patterns: " + "; ".join(patterns)
    )
    assert [plain(line) for line in written(found, 80)[1:3]] == [
        "         Closest patterns:",
        f"           {patterns[0]}",
    ]
    assert [plain(line) for line in written(found, 40)[1:6]] == [
        "         Closest patterns:",
        "           the letter to {name}",
        "             is written",
        "           the total of {count} orders",
        "             is made",
    ]
    assert written(found, None)[2] == f"  {found.hint}"  # a program reads it as it always did


def test_the_command_to_run_next_stands_last_and_plain() -> None:
    on = screen(80)
    failure("no address", "Why.", "Go on with: skein resume 1", screen=on)
    assert on.stream.getvalue().splitlines()[1:] == [  # type: ignore[attr-defined]
        "         \x1b[2mWhy.\x1b[0m",
        "         \x1b[2mgo on with:\x1b[0m skein resume 1",
    ]


def test_the_state_is_bold_only_when_no_result_follows() -> None:
    def first(**options: Any) -> str:
        on = screen(80)
        failure("no address", "Why.", "Look again.", screen=on, **options)
        return on.stream.getvalue().splitlines()[0]  # type: ignore[attr-defined, no-any-return]

    assert first() == "\x1b[1m\x1b[31mfailed\x1b[0m\x1b[0m   no address"
    assert first(ends=False) == "\x1b[31mfailed\x1b[0m   no address"
    assert first(word="warning") == "\x1b[33mwarning\x1b[0m  no address"  # the command goes on


@pytest.mark.parametrize("width", [24, 40, 80])
def test_the_code_is_dim_wherever_it_stands(width: int) -> None:
    lines = written(Problem("P002", "no P002 here", Location("flows/a.skein", 3, 5)), width)
    assert "".join(lines).count("\x1b[2mP002\x1b[0m") == 1
    assert plain("".join(lines)).count("P002") == 2


def test_a_failure_without_a_code_has_its_three_lines_too() -> None:
    on = screen(None)
    failure("skein: gone", "It was here.", "Look again.", screen=on)
    assert on.stream.getvalue() == "skein: gone\n  It was here.\n  Look again.\n"  # type: ignore[attr-defined]


def test_a_code_that_is_not_known_still_has_three_lines() -> None:
    assert len(written(Problem("X999", "odd"), None)) == 3


def test_every_code_of_the_source_has_its_words_and_no_other() -> None:
    used = {
        code
        for path in SOURCE.rglob("*.py")
        if path.name != "codes.py"
        for code in re.findall(r"[\"']([A-Z]\d{3})[\"']", path.read_text())
    }
    assert set(CODES) == used


@pytest.mark.parametrize("code", sorted(CODES))
def test_the_words_of_a_code_are_short_and_say_one_thing_each(code: str) -> None:
    for text in CODES[code]:
        assert (text[0].isupper() or text.startswith("skein")) and len(text) <= 80, text
        assert text.endswith(".") or text.split(": ")[-1].startswith(("skein ", "RUN ["))
        assert not re.search(r"—|please|simply|just |powerful|smart|seamless", text, re.I)
