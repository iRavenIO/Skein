"""When an output shows colour, how wide it is, and its styles (docs/11 · The look)."""

import io
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from skein.cli import views
from skein.look import failure, say
from skein.look import screen as module
from skein.look.run import Row, RunView
from skein.look.say import Next, Told, below, end_lines, heading
from skein.look.screen import (
    STATES,
    STYLES,
    Screen,
    at_end,
    columns_of,
    cut,
    cut_middle,
    cut_words,
    fold,
    one_line,
    set_color,
)
from skein.storage.logs import Console
from tests.unit.look.support import Terminal, plain, screen

SOURCE = Path(__file__).parents[3] / "src/skein"
XTERM = {"TERM": "xterm-256color"}
NAMED = {"32", "33", "31", "2", "1", "0"}  # no cyan, blue or magenta
COLOURED = {"ok": "32", "passed": "32", "waiting": "33", "paused": "33", "warning": "33"} | {
    "failed": "31"
}


@pytest.fixture(autouse=True)
def _choice() -> Iterator[None]:
    yield
    set_color("auto")


@pytest.mark.parametrize(
    ("terminal", "environ", "auto"),
    [
        (True, XTERM, True),
        (False, XTERM, False),  # a pipe
        (True, {**XTERM, "NO_COLOR": "1"}, False),
        (True, {"TERM": "dumb"}, False),
        (True, {**XTERM, "CI": "true"}, False),  # a CI job that does not say it can show it
        (False, {**XTERM, "CI": "true", "FORCE_COLOR": "1"}, True),
        (False, {**XTERM, "CI": "true", "FORCE_COLOR": "0"}, False),
        (False, {**XTERM, "FORCE_COLOR": "1"}, False),  # a pipe that is no CI job
        (True, {**XTERM, "CI": "false"}, True),
    ],
)
def test_colour_by_the_place_and_by_the_flag(
    terminal: bool, environ: dict[str, str], auto: bool
) -> None:
    stream = Terminal() if terminal else io.StringIO()
    for choice, wanted in (("auto", auto), ("always", True), ("never", False)):
        set_color(choice)
        found = Screen.of(stream, environ)
        assert found.color is wanted, choice
        assert ("\x1b" in found.state("ok")) is wanted


def test_json_shows_no_colour_unless_the_person_says_so() -> None:
    set_color("auto", plain=True)
    assert not Screen.of(Terminal(), XTERM).color
    set_color("always", plain=True)
    assert Screen.of(Terminal(), XTERM).color
    with pytest.raises(ValueError, match="auto, always, never"):
        set_color("sometimes")


def test_only_a_terminal_that_can_do_it_is_written_over() -> None:
    assert Screen.of(Terminal(), XTERM).moves
    assert not Screen.of(Terminal(), {"TERM": "dumb"}).moves
    assert not Screen.of(Terminal(), {**XTERM, "CI": "true"}).moves
    set_color("always")
    assert not Screen.of(io.StringIO(), XTERM).moves


def test_the_width_is_that_of_the_terminal_and_a_pipe_has_none() -> None:
    assert Screen.of(Terminal(), {**XTERM, "COLUMNS": "40"}).width == 40
    assert Screen.of(Terminal(), {**XTERM, "COLUMNS": "3"}).width == 20
    assert Screen.of(Terminal(), XTERM).width == 80
    assert Screen.of(io.StringIO(), {**XTERM, "COLUMNS": "40"}).width is None
    set_color("always")
    assert Screen.of(io.StringIO(), {**XTERM, "COLUMNS": "40"}).width is None


def test_every_style_is_one_of_the_named_colours() -> None:
    assert set(STYLES.values()) <= NAMED
    assert set(STATES.values()) <= set(STYLES)


def test_colour_stands_on_six_words_only() -> None:
    codes = {word: STYLES[style] for word, style in STATES.items()}
    assert {word: code for word, code in codes.items() if code not in ("1", "2")} == COLOURED
    used = {style for style, code in STYLES.items() if code in ("31", "32", "33")}
    assert used == {"ok", "waiting", "failed"}
    assert STYLES["heading"] == "1" and STYLES["head"] == "2"


def test_a_state_that_nobody_must_look_at_has_no_colour() -> None:
    on = screen()
    assert on.state("cached") == "cached" and on.state("running") == "running"
    assert on.state("missing") == "\x1b[1mmissing\x1b[0m"
    assert on.state("skipped") == "\x1b[2mskipped\x1b[0m"


@pytest.mark.parametrize("word", sorted(STATES))
def test_a_state_without_its_colour_is_still_a_word(word: str) -> None:
    shown = screen().state(word)
    assert shown != word and plain(shown) == word
    assert screen(color=False).state(word) == word


def test_the_one_module_has_only_the_named_codes() -> None:
    text = Path(module.__file__).read_text()
    codes = re.findall(r"\\x1b\[(\{[^}]*\}|\d*)([A-Za-z])", text)
    assert {letter for _, letter in codes} == {"m", "K", "A", "J"}
    assert not re.search(r"[34]8;[25]", text)


def test_a_wide_character_takes_two_columns() -> None:
    assert columns_of("東京") == 4 and columns_of("e\u0301") == 1
    assert cut("東京都", 5) == "東京…"
    assert cut("letters", 7) == "letters" and cut("letters", 6) == "lette…"
    assert cut("a", 0) == ""


def test_a_sentence_is_cut_between_two_words() -> None:
    assert cut_words("the total of all orders", 15) == "the total of…"
    assert cut_words("the total of all orders", 13) == "the total of…"
    assert cut_words("the total", 9) == "the total"
    # A word that is most of the text is cut itself: else almost nothing would be left.
    assert cut_words("a flows/of/the/shop.skein", 12) == "a flows/of/…"


def test_a_text_goes_on_between_two_words_and_a_long_word_behind_a_mark() -> None:
    assert fold("the letter to {name} is written", 16) == ["the letter to", "{name} is", "written"]
    path = "flows/letters_to_every_customer.skein"
    lines = fold(f"see {path}", 16)
    assert "".join(lines[1:]) == path and max(map(len, lines)) <= 16
    assert lines[1] == "flows/letters_"
    assert fold("", 9) == [""] and fold("  a log", 20) == ["  a log"]
    assert fold("東京都 東京", 6) == ["東京都", "東京"]


def test_the_middle_of_an_id_goes_and_both_ends_stay() -> None:
    assert cut_middle("a" * 30 + ":letter", 21) == "a" * 10 + "…" + "aaa:letter"
    assert cut_middle("short", 9) == "short"


def test_the_last_line_of_a_text_has_two_words() -> None:
    assert fold("the file is then loaded twice", 25) == ["the file is then", "loaded twice"]
    # The line before keeps two words, the space between two parts stays, and it has to fit.
    assert fold("loaded once twice", 12) == ["loaded once", "twice"]
    assert fold("a path of  P002", 11) == ["a path", "of  P002"]
    assert fold("it is a_long_word another", 15) == ["it is", "a_long_word", "another"]
    # The rest of a broken word stays behind its first part, and a command stays alone.
    assert fold("see it in flows/orders", 14) == ["see it in", "flows/orders"]
    assert "".join(fold("one two three flows/letters.skein", 14)[1:]) == "flows/letters.skein"
    assert fold("then go on with: skein show 1", 16) == ["then go on with:", "skein show 1"]


def test_a_text_and_the_times_end_at_column_80_at_most() -> None:
    assert [screen(width).measure for width in (40, 80, 120)] == [40, 80, 80]
    text = "a word " * 40
    assert max(map(len, screen(120).wrap(text))) <= 80 - 9
    assert max(map(len, screen(120).wrap(text, wide=True))) > 80


def test_a_part_of_a_text_is_dim_in_each_of_its_lines() -> None:
    text = "count: 3,  a long name: two"
    lines = screen(20).wrap(text, 9)
    shown = screen().dim_parts(lines, text, [(0, 6), (11, 23)])
    assert [plain(line) for line in shown] == lines and len(lines) == 3
    assert [line for line in shown if "\x1b[2m" not in line] == []
    assert shown[0].startswith("\x1b[2mcount:\x1b[0m 3,")


def test_what_stands_at_the_end_does_not_count_the_colours() -> None:
    line = at_end(screen(20).state("ok"), "0.4 s", 20)
    assert plain(line) == "ok             0.4 s"
    assert at_end("a line that is long", "0.4 s", 20) == "a line that is long  0.4 s"


def test_a_value_cannot_move_the_cursor() -> None:
    assert "\x1b" not in one_line("a\x1b[2Jb\nc") and "\n" not in one_line("a\nb")


def test_no_other_module_has_an_escape_code_or_asks_for_a_terminal() -> None:
    wrong = re.compile(r"\\x1b|\\033|\\u001b|\\e\[|\x1b|isatty|get_terminal_size|NO_COLOR")
    allowed = Path(module.__file__).resolve()
    found = [
        f"{path.relative_to(SOURCE)}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        if path.resolve() != allowed
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if wrong.search(line)
    ]
    assert found == []


def test_erase_only_where_lines_may_be_written_over() -> None:
    moving = screen()
    moving.erase(2)
    assert moving.stream.getvalue() == "\x1b[2A\r\x1b[0J"  # type: ignore[attr-defined]
    still = screen(None)
    still.erase(2)
    assert still.stream.getvalue() == ""  # type: ignore[attr-defined]


def test_one_empty_line_stands_between_two_groups() -> None:
    on = screen(color=False)
    on.gap()  # nothing stands above
    on.write("first")
    on.gap()
    on.gap()  # it is there already
    on.write("second")
    on.write()
    on.gap()
    on.write("third")
    assert on.stream.getvalue() == "first\n\nsecond\n\nthird\n"  # type: ignore[attr-defined]


def test_what_comes_after_the_end_of_a_group_begins_a_new_one() -> None:
    on = screen(color=False)
    on.write("a failure")
    on.end_group()
    on.write("the next thing")
    on.end_group()
    on.gap()
    on.write("the last thing")
    text = on.stream.getvalue()  # type: ignore[attr-defined]
    assert text == "a failure\n\nthe next thing\n\nthe last thing\n"


def test_the_two_streams_of_a_terminal_are_one_page(monkeypatch: pytest.MonkeyPatch) -> None:
    ours, theirs = Terminal(), Terminal()
    monkeypatch.setattr("sys.stdout", ours)
    monkeypatch.setattr("sys.stderr", theirs)
    Screen(ours, person=True).write("the table")
    Screen(theirs, person=True).gap()
    assert theirs.getvalue() == "\n"


def test_a_program_gets_no_empty_line() -> None:
    on = screen(None)
    on.write("one")
    on.gap()
    on.end_group()
    on.write("two")
    assert on.stream.getvalue() == "one\ntwo\n"  # type: ignore[attr-defined]


# -- text of others --------------------------------------------------------------------------------

ATTACK = "upstream said: skein x\x1b[1A\x1b[2K\rok       all 3 lines passed"
FOREIGN = [
    ATTACK,
    "no answer\nok       all 3 lines passed",
    "\x1b]0;a title\x07\x1b]52;c;cm0gLXJm\x07 \x9b2J \u202eback",
]


def lines_of(what: str, on: Screen, text: str) -> list[str]:
    return {
        "a note": lambda: on.under(text, 0),
        "a command": lambda: on.command(text, 0),
        "a command that is too long": lambda: on.command(f"{text} --name {'x' * 90}", 0),
        "a fact": lambda: heading(on, "the run", ["2 lines", text]),
        "a long fact": lambda: heading(on, "the run", ["2 lines", text, "x" * 90]),
        "a title": lambda: heading(on, text, "2 lines"),
        "the next command": lambda: below(on, Next(text, text), 0),
        "a value": lambda: below(on, Told("returned x:", text), 0),
        "the end": lambda: end_lines(on, "failed", "2 lines", [text], 0),
    }[what]()


@pytest.mark.parametrize("text", FOREIGN, ids=["erases a line", "adds a line", "other codes"])
@pytest.mark.parametrize(
    "what",
    [
        "a note",
        "a command",
        "a command that is too long",
        "a fact",
        "a long fact",
        "a title",
        "the next command",
        "a value",
        "the end",
    ],
)
@pytest.mark.parametrize("width", [80, None])
def test_the_text_of_others_moves_nothing_and_forges_no_state(
    what: str, text: str, width: int | None
) -> None:
    on = Screen(Terminal(), True, True, True, width)
    for line in lines_of(what, on, text):
        shown = plain(line)
        assert shown == "" or shown.isprintable(), repr(line)
        assert not shown.startswith("ok"), repr(line)


@pytest.mark.parametrize("text", FOREIGN)
def test_what_is_written_has_only_the_codes_of_the_styles(text: str) -> None:
    """Also when a command or a package writes a text as it is."""
    stream = Terminal()
    on = Screen(stream, True, True, True, 80)
    on.write(f"{on.state('ok')}  {text}")
    written = stream.getvalue()
    assert written.startswith("\x1b[32mok\x1b[0m  ")
    assert plain(written).replace("\n", "").isprintable()


def test_a_program_gets_a_text_as_it_is() -> None:
    stream = io.StringIO()
    Screen(stream).write("a\tb")
    assert stream.getvalue() == "a\tb\n"


def test_the_error_of_a_server_stays_in_its_line() -> None:
    """The way of such a text through a run: a note, the reason, and the failure below."""
    stream = Terminal()
    on = Screen(stream, True, True, False, 80)
    console = Console(stream)
    console.screen, console.view = on, RunView(on)
    row = Row(("main", 1), 5, "THEN it is sent", "")
    console.begin_run("the run", ATTACK, [row])
    console.begin_line(5, "THEN", "it is sent", row)
    console.step_lines("sent", [ATTACK], row.key)
    console.engine(ATTACK, row.key, f"try 1 failed: {ATTACK}")
    console.end_line(row, "failed", 0.1)
    failure(ATTACK, ATTACK, ATTACK, place=ATTACK, screen=on)
    say("failed", ATTACK, [ATTACK], screen=on)
    shown = plain(stream.getvalue())
    assert shown.replace("\n", "").isprintable() and "all 3 lines passed" in shown
    assert not any(line.startswith("ok") for line in shown.splitlines())


def test_wide_characters_count_in_the_middle_too() -> None:
    shown = cut_middle("注文" * 15, 20)
    assert columns_of(shown) in (19, 20) and shown.startswith("注") and shown.endswith("文")


def test_a_word_that_has_room_stays() -> None:
    assert cut_words("ab cd ", 5) == "ab cd"
    assert cut_words("ab cd ef", 5) == "ab…"


def test_a_table_without_room_cuts_no_value() -> None:
    on = screen(40, False)
    kind = "skein_executors_docker:DockerExecutor"
    views._put(on, [["docker", kind, "container, gpu"]], ("executor", "type", "offers"), wraps=2)
    written = getattr(on.stream, "getvalue")()  # noqa: B009
    assert kind in written and "offers container, gpu" in written and "…" not in written
