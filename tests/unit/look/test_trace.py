"""A person sees one line of a Python traceback: where the step stopped (docs/11 · The look)."""

from dataclasses import replace
from pathlib import Path

import pytest

from skein.look.run import Row, RunView
from skein.look.trace import grouped
from tests.look.picture import screen_of
from tests.unit.look.support import plain, screen

ROW = Row(("1", 3), 3, "", "the letter is written")
ROOT = Path("/work/shop")
HEAD = "Traceback (most recent call last):"


def frame(file: str, line: int, function: str) -> list[str]:
    return [f'  File "{file}", line {line}, in {function}', "    raw = method()", "    ^^^^^"]


RAISED = [
    HEAD,
    *frame("/opt/skein/worker/execute.py", 319, "_execute"),
    *frame("/work/shop/steps/shop.py", 34, "letter"),
    *frame("/work/shop/.venv/lib/python3.12/site-packages/post/send.py", 8, "send"),
    "RuntimeError: the printer has no paper",
    "",
]
CHAINED = [
    *RAISED,
    "During handling of the above exception, another exception occurred:",
    "",
    HEAD,
    *frame("/work/shop/steps/shop.py", 41, "again"),
    "ValueError: two lines",
    "of a message",
    "",
]


def noted(lines: list[str], width: int | None = 80, then: str = "") -> list[str]:
    """What stands under a line that said this and then ended."""
    view = RunView(replace(screen(width or 80), width=width, moves=False), root=ROOT)
    view.begin("orders.skein", "1 line", [ROW])
    view.start(ROW)
    for text in grouped(lines):
        view.note(ROW.key, text)
    if then:
        view.note(ROW.key, then)
    view.end(ROW, "failed", 0.1)
    view.close()
    seen = [plain(line).strip() for line in screen_of(view.screen.stream.getvalue())]  # type: ignore[attr-defined]
    return seen[next(n for n, line in enumerate(seen) if line.startswith("failed")) + 1 :]


@pytest.mark.parametrize("width", [80, None])
def test_a_traceback_is_the_last_line_of_it_that_is_in_the_project(width: int | None) -> None:
    said = "try 1 failed: the printer has no paper"
    assert noted(RAISED, width, then=said) == ["steps/shop.py:34 in letter", said]


@pytest.mark.parametrize(
    "then", ["", "try 1 failed: the printer", "try 1 failed: failed", "tries again in 2 s"]
)
def test_the_exception_stays_unless_the_next_note_says_it(then: str) -> None:
    seen = noted(RAISED, then=then)
    assert seen[:2] == ["steps/shop.py:34 in letter", "RuntimeError: the printer has no paper"]


def test_the_cause_of_another_failure_stays() -> None:
    cause = [HEAD, *frame("/work/shop/steps/shop.py", 9, "find"), "KeyError: 'zip'", ""]
    seen = noted([*cause, *RAISED], then="try 1 failed: the printer has no paper")
    assert seen == [
        "steps/shop.py:9 in find",
        "KeyError: 'zip'",
        "",
        "steps/shop.py:34 in letter",
        "try 1 failed: the printer has no paper",
    ]


def test_a_message_of_several_lines_is_one_with_that_of_the_try() -> None:
    lines = [HEAD, *frame("/work/shop/a.py", 1, "one"), "a.B: two lines", "of it", ""]
    said = "try 2 failed: two lines\nof it"
    assert noted(lines, then=said) == ["a.py:1 in one", "try 2 failed: two lines of it"]
    assert noted(lines)[:3] == ["a.py:1 in one", "a.B: two lines", "of it"]


def test_a_long_exception_is_whole() -> None:
    message = "E: " + "word " * 60 + "end"
    seen = noted([HEAD, *frame("/work/shop/a.py", 1, "one"), message, ""])
    assert " ".join(seen[1:]).split() == message.split()


def test_an_indented_text_is_no_frame() -> None:
    lines = [HEAD, *frame("/work/shop/a.py", 1, "one"), "  2 orders were not sent"]
    assert noted(lines)[:2] == ["a.py:1 in one", "2 orders were not sent"]


def test_without_a_frame_in_the_project_it_is_the_last_frame() -> None:
    lines = [HEAD, *frame("/opt/a.py", 1, "one"), *frame("/opt/b.py", 2, "two"), "E: no", ""]
    assert noted(lines) == ["/opt/b.py:2 in two", "E: no", ""]


def test_of_chained_exceptions_each_stands_with_its_place() -> None:
    seen = noted(CHAINED, then="try 1 failed: two lines\nof a message")
    assert [line for line in seen if line] == [
        "steps/shop.py:34 in letter",
        "RuntimeError: the printer has no paper",
        "During handling of the above exception, another exception occurred:",
        "steps/shop.py:41 in again",
        "try 1 failed: two lines of a message",
    ]


def test_the_line_fits_a_narrow_terminal() -> None:
    seen = noted([HEAD, *frame(f"/opt/{'long/' * 20}b.py", 2, "two"), "E: no", ""], 40)
    (shown,) = [line for line in seen if line.endswith("b.py:2 in two")]
    assert len(shown) <= 31


def test_what_stands_around_a_traceback_stays() -> None:
    warned = "WARNING: 3 of 5 orders were NOT sent"
    lines = ["before", *RAISED[:-1], warned, "total 2", ""]
    assert noted(lines) == [
        "before",
        "steps/shop.py:34 in letter",
        "RuntimeError: the printer has no paper",
        warned,
        "total 2",
        "",
    ]


def test_a_text_that_cannot_be_read_is_shown_as_it_is() -> None:
    assert noted([HEAD, "nothing of a frame", ""])[:2] == [HEAD, "nothing of a frame"]
