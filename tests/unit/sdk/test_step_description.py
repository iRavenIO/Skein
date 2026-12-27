from pathlib import Path

import pytest

from skein import Result, Then, then
from skein.cli import main
from skein.sdk.contract import step_hash

WRAPPED = '''from skein import Result, then


@then("work")
def work(ctx):
    """Read the ticket and find
    the product it is about.

    The product is one of the names in the catalog.
    It is empty when none fits.

    Costs one model call.
    """
    return Result(0)
'''


def test_a_first_sentence_over_two_lines_is_whole() -> None:
    @then("one")
    def one(ctx):  # type: ignore[no-untyped-def]
        """Read the ticket and find
        the product it is about."""
        return Result(0)

    assert one.to_def().description == "Read the ticket and find the product it is about."


def test_the_description_is_the_first_paragraph() -> None:
    class Two(Then):
        """Read the ticket.

        It is one row.
        """

        pattern = "two"

        def run(self, ctx):  # type: ignore[no-untyped-def]
            return Result(0)

    definition = Two.to_def()
    assert definition.description == "Read the ticket."
    assert definition.details == "It is one row."


def test_a_description_of_its_own_wins_and_the_docstring_is_the_details() -> None:
    @then("three", description="Short.")
    def three(ctx):  # type: ignore[no-untyped-def]
        """Long text."""
        return Result(0)

    assert three.to_def().description == "Short."
    assert three.to_def().details == "Long text."


def test_only_the_description_is_part_of_the_step_hash() -> None:
    @then("four")
    def four(ctx):  # type: ignore[no-untyped-def]
        """Same."""
        return Result(0)

    before = step_hash(four.to_def())
    four.__doc__ = "Same.\n\nMore."
    assert step_hash(four.to_def()) == before


def test_describe_shows_the_whole_docstring_and_the_catalog_the_description(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(WRAPPED)
    (tmp_path / "skein.toml").write_text("")
    monkeypatch.chdir(tmp_path)
    assert main(["describe", "work"]) == 0
    shown = capsys.readouterr().out
    assert "Read the ticket and find the product it is about." in shown
    assert "It is empty when none fits." in shown and "Costs one model call." in shown
    assert main(["catalog"]) == 0
    catalog = capsys.readouterr().out
    assert "Read the ticket and find the product it is about." in catalog
    assert "It is empty when none fits." not in catalog
