"""The rows 108 to 112 of docs/12, on `examples/tickets`: what 0.7.0 added to the language."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api import Run

EXAMPLE = Path(__file__).parents[2] / "examples/tickets"
ANSWER = {"help": "data/help.md", "tickets": "data/tickets.csv"}
WELCOME = {"customers": "data/customers.csv"}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "tickets"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".runs", "__pycache__"))
    monkeypatch.chdir(project)
    return project


def run(root: Path, flow: str, inputs: dict[str, Any]) -> Run:
    found = Skein(root).run(root / f"flows/{flow}.skein", inputs)
    assert found.status == "passed", found.explain()
    return found


def outbox(root: Path) -> list[dict[str, Any]]:
    path = root / ".runs/outbox.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_the_example_has_no_problem() -> None:
    assert Skein(EXAMPLE).check_all(strict=True) == ([], [])


def test_row_108_with_binding(root: Path) -> None:
    planned = Skein(root).plan(root / "flows/answer-tickets.skein", ANSWER)
    assert planned.plan is not None and planned.problems == ()
    drivers = {line.ref_name: line.drivers for line in planned.plan.lines if line.drivers}
    assert drivers["kind"] == {"model_fast": "model_fast"}
    assert drivers["draft"] == {"writer": "model_smart", "judge": "model_fast"}


def test_row_109_needs(root: Path) -> None:
    run(root, "answer-tickets", ANSWER)
    (issue,) = [sent for sent in outbox(root) if sent["kind"] == "issue"]
    assert issue["subject"] == "Hello"
    assert issue["text"].strip() == "the label was not clear: Do you like cats?"


def test_row_110_requires(root: Path) -> None:
    config = root / "skein.toml"
    config.write_text(config.read_text().replace('offers = ["container"]', "offers = []"))
    found = Skein(root).run(root / "flows/answer-tickets.skein", ANSWER)
    assert found.status == "invalid" and [p.code for p in found.problems] == ["P022"]


def test_row_111_once(root: Path) -> None:
    first, second = (run(root, "answer-tickets", ANSWER) for _ in range(2))
    assert first.outputs("answers") == second.outputs("answers")
    kinds = sorted(sent["kind"] for sent in outbox(root))
    assert kinds == ["issue", "mail", "mail", "message", "message"]


def test_row_112_once_scenario(root: Path) -> None:
    first = run(root, "welcome", WELCOME)
    with (root / "data/customers.csv").open("a") as stream:
        stream.write("cat@example.org,Cat\n")
    second = run(root, "welcome", WELCOME)
    results = second.outputs("all")["results"]
    assert results[:2] == first.outputs("all")["results"] and len(results) == 3
    assert [sent["to"].split("@")[0] for sent in outbox(root)] == ["ann", "bob", "cat"]
