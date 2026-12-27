"""A doc string may hold references (docs/20 · Doc strings)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run

STEPS = '''from skein import Result, then


@then("say", outputs={"said": str}, cache=True)
def say(ctx, text):
    """Say a text."""
    return Result(0, outputs={"said": text})
'''
PLAIN = 'Answer as {"label": "x", "n": {"a": 1}}.\nDates look like \\d{4}. {} { }}'


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "t.jsonl").write_text('{"Company": "Visa"}\n{"Company": "Bank"}\n')
    return tmp_path


def doc(text: str) -> str:
    lines = "".join(f"      {line}\n" for line in text.split("\n"))
    return f'    THEN say\n      """\n{lines}      """\n      AS [x]\n'


def run(root: Path, text: str) -> Run:
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Ticket]\n      AS [all]\n\n"
        f"  SCENARIO OUTLINE: Ticket\n{doc(text)}    RETURN {{x.said}}\n"
        "    PER [ticket] IN {input.t}\n"
    )
    return Skein(root).run("f.skein", inputs={"t": "t.jsonl", "who": "Ann"})


def said(found: Run) -> list[str]:
    assert found.status == "passed", found.explain()
    values: list[str] = found.outputs("all")["results"]
    return values


def test_row_90_each_pass_gets_its_own_text(root: Path) -> None:
    found = run(root, 'Policy of {ticket.Company}.\nFor {input.who}: {"a": "{ticket.Company}"}')
    assert said(found) == [
        f'Policy of {name}.\nFor Ann: {{"a": "{name}"}}' for name in ("Visa", "Bank")
    ]


def test_a_doubled_brace_is_text(root: Path) -> None:
    assert said(run(root, "Write {{ticket.Company}} for {ticket.Company}"))[0] == (
        "Write {ticket.Company} for Visa"
    )
    assert said(run(root, "Write {{name}}"))[0] == "Write {name}"


def test_an_unknown_name_is_a_problem(root: Path) -> None:
    assert [p.code for p in run(root, "Of {compny}").problems] == ["D011"]


def test_a_doc_string_without_references_is_passed_as_before(root: Path) -> None:
    (root / "f.skein").write_text("FLOW: F\n  SCENARIO: Main\n" + doc(PLAIN))
    found = Skein(root).run("f.skein")
    assert found.status == "passed", found.explain()
    assert found.outputs("x") == {"said": PLAIN}
    assert found.dir is not None
    records = [json.loads(x) for x in (found.dir / "journal.jsonl").read_text().splitlines()]
    job = next(r["job"] for r in records if r["type"] == "attempt.started")
    assert job["params"] == {"text": PLAIN}
