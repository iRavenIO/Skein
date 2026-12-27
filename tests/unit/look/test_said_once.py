"""What a person reads of a failure: one form of the next command, short paths, one cause."""

import pytest

from skein import look
from skein.look.screen import set_color
from skein.model.feature import Location
from skein.model.plan import Problem


def said(capsys: pytest.CaptureFixture[str], problem: Problem) -> str:
    set_color("always")
    try:
        look.problem(problem)
    finally:
        set_color("auto")
    return look.screen.CODE.sub("", capsys.readouterr().err)


def test_a_flow_that_is_not_there_is_said_once(capsys: pytest.CaptureFixture[str]) -> None:
    gone = "/x/y/none.skein"
    message = f"cannot read {gone}: [Errno 2] No such file or directory: '{gone}'"

    text = said(capsys, Problem("P005", message, Location("flows/none.skein", 1)))

    assert "failed   flows/none.skein  P005  there is no such file\n" in text
    assert "Errno" not in text
