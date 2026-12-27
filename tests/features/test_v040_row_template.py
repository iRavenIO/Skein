"""Text built from the fields of a row: the worker fills the template (docs/20 · Loop
variables)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api import Run

STEPS = '''from skein import Result, then


@then("say {text}", outputs={"said": str}, cache=True)
def say(ctx, text):
    """Say a text."""
    return Result(0, outputs={"said": text})


@then("keep", outputs={"cells": list[str]})
def keep(ctx, table):
    """Keep the cells of a table."""
    return Result(0, outputs={"cells": [cell for row in table for cell in row.values()]})


@then("make a name", outputs={"name": str})
def name(ctx):
    """Make a name."""
    return Result(0, outputs={"name": "Ann"})
'''
OUTLINE = """FLOW: F
  SCENARIO: Main
    THEN make a name
      AS [made]
    RUN [Ticket]
      AS [all]

  SCENARIO OUTLINE: Ticket
{lines}
    PER [ticket] IN {{input.tickets}}
"""
TICKETS = [
    {"Subject": "Card", "Issue": "lost {it}", "Company": "Visa"},
    {"Subject": "Login", "Issue": None, "Company": "Visa"},
]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "tickets.jsonl").write_text("".join(json.dumps(t) + "\n" for t in TICKETS))
    return tmp_path


def run(root: Path, lines: str) -> Run:
    (root / "f.skein").write_text(OUTLINE.format(lines=lines))
    return Skein(root).run("f.skein", inputs={"tickets": "tickets.jsonl"})


def results(found: Run) -> list[Any]:
    assert found.status == "passed", found.explain()
    values: list[Any] = found.outputs("all")["results"]
    return values


def test_row_89_a_parameter_is_filled_from_row_fields(root: Path) -> None:
    line = "    THEN say {ticket.Subject} / {ticket.Issue} for {made.name} at 0\n"
    found = run(root, line + "      AS [x]\n    RETURN {x.said}")
    assert results(found) == ["Card / lost {it} for Ann at 0", "Login /  for Ann at 0"]


def test_a_table_cell_is_filled(root: Path) -> None:
    found = run(
        root,
        "    THEN keep\n      | what |\n      | {ticket.Subject}! |\n      | {ticket.Company} |\n"
        "      AS [x]\n    RETURN {x.cells}",
    )
    assert results(found) == [["Card!", "Visa"], ["Login!", "Visa"]]


def test_the_engine_never_reads_a_row(root: Path) -> None:
    found = run(root, "    THEN say {ticket.Subject}\n    RETURN {ticket.Subject}")
    assert [p.code for p in found.problems] == ["D013"]


def test_an_unknown_field_fails_the_index(root: Path) -> None:
    found = run(root, "    THEN say about {ticket.Topic}!\n")
    assert found.status == "failed" and found.failure is not None
    assert "Topic" in found.failure.message


@pytest.mark.own_executor
def test_the_filled_text_is_the_cache_key(root: Path) -> None:
    found = run(root, "    THEN say from {ticket.Company}!\n      AS [x]\n    RETURN {x.said}")
    assert results(found) == ["from Visa!"] * 2
    said = [e["attempts"][0]["result"] for e in found.executions if e["line"] == 9]
    assert [bool(result.get("cached")) for result in said] == [False, True]
