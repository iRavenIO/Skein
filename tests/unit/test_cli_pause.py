"""The prompt of `--pause` in a terminal (T14.3): answers, end of input and Ctrl-C."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from skein.api import Run
from skein.cli import PROMPT, _answer, _line_row
from skein.cli.controls import question
from tests.unit.look.support import plain, screen


def reader(*answers: str | type[BaseException]) -> Callable[[str], str]:
    items: Iterator[str | type[BaseException]] = iter(answers)

    def read(prompt: str) -> str:
        assert prompt.startswith(PROMPT)
        item = next(items)
        if isinstance(item, type):
            raise item()
        return item

    return read


def test_enter_c_s_and_q_are_the_answers() -> None:
    assert _answer(reader("")) == ""
    assert _answer(reader(" C ")) == "c"
    assert _answer(reader("s")) == "s"
    assert _answer(reader("q")) == "q"


def test_an_unknown_answer_asks_again(capsys: pytest.CaptureFixture[str]) -> None:
    assert _answer(reader("x", "c")) == "c"
    assert "answer with Enter, c, s or q" in capsys.readouterr().out


def test_the_end_of_input_and_ctrl_c_are_q() -> None:
    assert _answer(reader(EOFError)) == "q"
    assert _answer(reader(KeyboardInterrupt)) == "q"


def test_the_row_of_a_line_without_a_run_folder() -> None:
    run = Run("r1", None, "paused", 3)
    row = _line_row(run, {"line": 8, "key": "kind", "by": "pause"})
    assert row == "line 8 [kind] passed in 0.0 s"
    after_outline = _line_row(
        run, {"line": 2, "key": None, "by": "pause", "passes": 4, "failed": 1}
    )
    assert after_outline == "line 2 passed in 0.0 s · 4 passes, 1 failed"


def test_the_question_fits_the_terminal_and_keeps_every_choice() -> None:
    assert question(screen(None)) == PROMPT  # a program reads what it always read
    whole = "Enter next line   c to the end   s show the line   q quit"
    assert plain(question(screen(80))) == plain(question(screen(60))) == whole
    asked = plain(question(screen(40))).splitlines()
    assert max(map(len, asked)) < 40 and "   ".join(asked) == whole


def test_the_keys_of_the_question_are_bold_and_their_words_dim() -> None:
    assert question(screen(80)).startswith("\x1b[1mEnter\x1b[0m \x1b[2mnext line\x1b[0m   ")
