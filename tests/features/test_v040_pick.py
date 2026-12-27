"""`WHEN pick {value}`: a route on a field of a row (docs/20 · Pick)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main

STEPS = '''from skein import Result, then


@then("handle {kind}", outputs={"kind": str})
def handle(ctx, kind):
    """Handle."""
    return Result(0, outputs={"kind": kind})
'''
FEATURE = """FLOW: F
  SCENARIO: Main
    RUN [Ticket]
      AS [all]

  SCENARIO OUTLINE: Ticket
    WHEN pick {{{field}}}
      AS [picked]
      ON [{condition}]
        GO to [Special]
    THEN handle {{picked}}
      AS [x]
    RETURN {{x.kind}}
    PER [ticket] IN {{input.tickets}}

  SCENARIO: Special
    THEN handle special
      AS [x]
    RETURN {{x.kind}}
"""
TICKETS = [
    {"Company": "Visa", "Age": 70, "Open": True, "More": {"tier": "gold"}},
    {"Company": "Bank", "Age": 20, "Open": False, "More": {"tier": "tin"}},
]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "tickets.jsonl").write_text("".join(json.dumps(t) + "\n" for t in TICKETS))
    return tmp_path


def run(root: Path, field: str, condition: str) -> Run:
    (root / "f.skein").write_text(FEATURE.format(field=field, condition=condition))
    return Skein(root).run("f.skein", inputs={"tickets": "tickets.jsonl"})


@pytest.mark.parametrize(
    ("field", "condition", "other"),
    [
        ("ticket.Company", "picked = Visa", "Bank"),
        ("ticket.Company", "value = Visa", "Bank"),
        ("ticket.Company", "picked != Bank", "Bank"),
        ("ticket.Company", "picked contains is", "Bank"),
        ("ticket.Age", "picked > 60", "20"),
        ("ticket.Age", "picked = 70", "20"),
        ("ticket.Open", "picked", "False"),
    ],
)
def test_row_91_a_row_field_routes(root: Path, field: str, condition: str, other: str) -> None:
    found = run(root, field, condition)
    assert found.status == "passed", found.explain()
    assert found.outputs("all")["results"] == ["special", other]


def test_a_whole_row_has_keys(root: Path) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Ticket]\n      AS [all]\n\n"
        "  SCENARIO OUTLINE: Ticket\n    WHEN pick {ticket}\n      AS [row]\n"
        "    THEN handle {row.value.More.tier}\n      AS [x]\n    RETURN {x.kind}\n"
        "    PER [ticket] IN {input.tickets}\n"
    )
    found = Skein(root).run("f.skein", inputs={"tickets": "tickets.jsonl"})
    assert found.status == "passed", found.explain()
    assert found.outputs("all")["results"] == ["gold", "tin"]


def test_the_short_name_is_only_for_pick(root: Path) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  THEN handle a\n    AS [x]\n  THEN handle {x}\n    AS [y]\n"
    )
    assert [p.code for p in Skein(root).run("f.skein").problems] == ["D011"]


def test_a_project_step_goes_first(root: Path) -> None:
    steps = root / "steps/s.py"
    steps.write_text(steps.read_text().replace("handle {kind}", "pick {kind}"))
    (root / "f.skein").write_text("FLOW: F\n  WHEN pick mine\n    AS [x]\n")
    assert Skein(root).run("f.skein").outputs("x") == {"kind": "mine"}


def test_pick_is_in_the_list_of_steps(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root)
    assert main(["describe", "pick"]) == 0
    assert "pick {value:json}" in capsys.readouterr().out
