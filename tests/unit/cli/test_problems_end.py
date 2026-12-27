"""The line after the problems of a flow (docs/11 · The look of the output)."""

import io
from collections.abc import Callable

import pytest

from skein.cli.common import changed, stopped_by
from skein.cli.listing import linted
from skein.model.feature import Location
from skein.model.plan import Problem
from tests.unit.look.support import Terminal, plain

ONE = Problem("P002", "no step", Location("a.skein", 3))
SAME_FILE = Problem("D001", "no line produces x", Location("a.skein", 5))
OTHER_FILE = Problem("P002", "no step", Location("b.skein", 3))
NO_PLACE = Problem("R001", "no run 'a'")


def last_line(
    monkeypatch: pytest.MonkeyPatch, found: list[Problem], warnings: list[Problem] | None = None
) -> str:
    for name in ("CI", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)
    terminal = Terminal()
    monkeypatch.setattr("sys.stdout", terminal)
    monkeypatch.setattr("sys.stderr", terminal)
    stopped_by(found, warnings or [])
    return plain(terminal.getvalue()).splitlines()[-1]


def test_it_counts_the_problems_and_their_files(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "1 problem" not in last_line(monkeypatch, [ONE])  # a count after one says nothing
    assert last_line(monkeypatch, [ONE, SAME_FILE]) == "failed   2 problems in 1 file"
    assert last_line(monkeypatch, [ONE, OTHER_FILE, NO_PLACE]) == "failed   3 problems in 2 files"
    assert "1 problem" not in last_line(monkeypatch, [NO_PLACE])
    assert last_line(monkeypatch, [ONE], [OTHER_FILE]) == "failed   1 problem in 1 file, 1 warning"


def test_warnings_alone_have_no_such_line(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not last_line(monkeypatch, [], [ONE]).startswith("failed")


def test_a_pipe_gets_no_new_line(monkeypatch: pytest.MonkeyPatch) -> None:
    pipe, errors = io.StringIO(), Terminal()
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.setattr("sys.stdout", pipe)
    monkeypatch.setattr("sys.stderr", errors)
    stopped_by([ONE])
    assert pipe.getvalue() == "" and "1 problem" not in errors.getvalue()


def _seen(monkeypatch: pytest.MonkeyPatch, write: Callable[[], None]) -> str:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr("sys.stdout", terminal := Terminal())
    write()
    return plain(terminal.getvalue())


def test_a_migration_ends_with_its_number_of_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _seen(monkeypatch, lambda: changed(4)).strip() == "ok       4 changes"
    assert _seen(monkeypatch, lambda: changed(0)) == ""
    assert (
        _seen(monkeypatch, lambda: changed(1, 2)).strip()
        == "failed   1 change, 2 lines to change by hand"
    )


def test_lint_says_what_it_found_and_where(monkeypatch: pytest.MonkeyPatch) -> None:
    for results, text in [
        ({"a": []}, "ok       no problems in a"),
        ({"a": [], "b": []}, "ok       no problems in 2 packages"),
        ({"a": [], "b": [ONE]}, ""),  # the problem above it says it
        ({"a": [ONE], "b": [ONE, SAME_FILE]}, "failed   3 problems in 2 packages"),
    ]:
        assert _seen(monkeypatch, lambda found=results: linted(found)).strip() == text  # type: ignore[misc]
