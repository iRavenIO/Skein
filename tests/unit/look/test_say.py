"""One sentence with its state."""

import io

import pytest

from skein.look import say
from skein.look.say import Next, Told, below, end_lines, heading, lower, next_in, sentence, told
from skein.look.screen import Screen
from tests.unit.look.support import plain, screen

RESUME = "skein resume 20261224-164813-da4a"


def test_the_state_stands_first_and_nothing_is_cut() -> None:
    lines = sentence(screen(30), "ok", "exported 12 files to the folder out", ["and one more"])
    assert lines[0].startswith("\x1b[32mok\x1b[0m       exported")
    assert [plain(line) for line in lines] == [
        "ok       exported 12 files to",
        "         the folder out",
        "         and one more",
    ]


def test_a_long_state_keeps_its_distance() -> None:
    assert plain(sentence(screen(), "otherwise", "by hand")[0]) == "otherwise by hand"


def test_a_program_gets_the_sentence_alone() -> None:
    stream = io.StringIO()
    say("ok", "exported 1 file to out", screen=Screen(stream))
    say("ok", "done", ["one", "two"], screen=Screen(stream))
    assert stream.getvalue() == "exported 1 file to out\ndone\n  one\n  two\n"


@pytest.mark.parametrize(
    ("word", "painted"),
    [
        ("passed", "\x1b[1m\x1b[32mpassed\x1b[0m\x1b[0m"),
        ("paused", "\x1b[1m\x1b[33mpaused\x1b[0m\x1b[0m"),
        ("failed", "\x1b[1m\x1b[31mfailed\x1b[0m\x1b[0m"),
        ("skipped", "\x1b[1mskipped\x1b[0m"),
    ],
)
def test_the_word_of_a_result_is_bold_and_its_count_is_not(word: str, painted: str) -> None:
    first, second = end_lines(screen(), word, "2 lines in 0.4 s", ["inputs: file"])
    assert first == f"{painted}{' ' * (9 - len(word))}2 lines in 0.4 s"
    assert second == "         \x1b[2minputs: file\x1b[0m"


def test_what_a_run_returned_is_plain_behind_a_dim_label() -> None:
    assert told('returned letters: ["a: b"]') == Told("returned letters:", '["a: b"]')
    assert told("metrics: tokens 3") == "metrics: tokens 3"
    assert below(screen(), told("returned total: 30")) == [
        "         \x1b[2mreturned total:\x1b[0m 30"
    ]


def test_a_long_value_goes_on_below_and_only_its_label_is_dim() -> None:
    lines = below(screen(30), Told("returned a_long_name_here:", "one two three four five six"))
    assert [plain(line) for line in lines] == [
        "         returned",
        "         a_long_name_here: one",
        "         two three four",
        "         five six",
    ]
    assert lines[1] == "         \x1b[2ma_long_name_here:\x1b[0m one"
    assert "\x1b" not in lines[2]


def test_the_command_to_run_next_has_one_form() -> None:
    """Dim and in lower case what it is for, plain and on the same line the command."""
    form = "         \x1b[2m{}\x1b[0m skein show 1"
    for why, said in (
        ("see it with:", "see it with:"),
        ("Correct it, then run from this line:", "correct it, then run from this line:"),
        ("It waits. Go on later with:", "it waits; go on later with:"),
    ):
        assert below(screen(), Next(why, "skein show 1")) == [form.format(said)]


@pytest.mark.parametrize("width", [40, 80])
def test_a_command_without_room_behind_its_sentence_stands_alone(width: int) -> None:
    found = next_in(f"Nothing runs while it waits. Go on later with: {RESUME}")
    assert found == Next("Nothing runs while it waits. Go on later with:", RESUME)
    *why, command = below(screen(width), found)
    assert command == (RESUME if width == 40 else f"         {RESUME}")
    if width == 40:
        assert why.pop() == ""
    assert why and all(line.startswith("         \x1b[2m") for line in why)


def test_the_facts_beside_a_title_break_between_two_of_them() -> None:
    facts = ["run 20261224-183814-f39a", "24 December, 18:38"]
    assert [plain(x) for x in heading(screen(80), "a.skein", facts)] == [
        "a.skein  run 20261224-183814-f39a, 24 December, 18:38"
    ]
    assert [plain(x) for x in heading(screen(40), "a.skein", facts)] == [
        "a.skein",
        "run 20261224-183814-f39a,",
        "24 December, 18:38",
    ]


def test_a_title_wider_than_the_terminal_goes_on_behind_a_mark() -> None:
    title = "flows/shop/letters-to-every-customer-of-the-shop.skein"
    lines = [plain(x) for x in heading(screen(40), title, "1 line")]
    # The count stands behind the end of the name, where it cannot be read as a part of it.
    assert lines == ["flows/shop/letters-to-every-customer-of-", "the-shop.skein  1 line"]


def test_the_title_of_a_group_is_not_that_of_what_is_in_it() -> None:
    for width, rule in ((40, 40), (120, 80)):
        title, line = heading(screen(width), "Task", "5 steps", group=True)
        assert [title] == heading(screen(width), "Task", "5 steps")
        assert line == f"\x1b[2m{'─' * rule}\x1b[0m"


def test_a_command_can_stand_without_a_sentence_and_a_sentence_without_a_command() -> None:
    assert next_in("uv lock") == Next("", "uv lock")
    assert below(screen(), Next("", "uv lock")) == ["         uv lock"]
    assert next_in("Write the closing }.") is None


def test_a_sentence_becomes_a_part_of_a_line() -> None:
    assert lower("Letters in one go.") == "letters in one go"
    assert lower("URL of the service") == "URL of the service"
    assert lower("") == ""
