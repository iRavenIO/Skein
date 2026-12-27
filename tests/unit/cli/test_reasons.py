"""Why an error of the API stops a command, and what to do now."""

import re
from pathlib import Path

import pytest

from skein.cli.reasons import REASONS, reasons, refused
from skein.look.codes import CODES
from skein.look.failures import AGAIN, UNKNOWN

SOURCE = Path(__file__).parents[3] / "src/skein"


def test_each_part_is_in_the_code() -> None:
    """A text that changes in the API takes its reason with it."""
    written = " ".join(path.read_text() for path in SOURCE.rglob("*.py") if path.stem != "reasons")
    joined = re.sub(r"\"\s*\n\s*f?\"", "", written)
    missing = [part for part, _, _ in REASONS if part.strip(" ;:") not in joined]
    assert not missing


def test_each_sentence_ends_and_is_short() -> None:
    for _, why, do in REASONS:
        assert why.endswith(".") and len(why) < 80 and len(do) < 80


def test_a_code_has_its_own_reason_and_an_unknown_error_the_general_one() -> None:
    assert reasons("P033 the stop matches no line") == CODES["P033"]
    assert reasons("something else") == (UNKNOWN, AGAIN)


def test_the_error_is_the_first_line(capsys: pytest.CaptureFixture[str]) -> None:
    refused(ValueError("no runs in .runs"), "skein show")
    assert capsys.readouterr().err.splitlines() == [
        "skein show: no runs in .runs",
        "  No flow has run in this project yet.",
        "  Run one: skein run <flow>",
    ]
