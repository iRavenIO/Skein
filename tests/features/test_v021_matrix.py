"""Stage 13, T13.14: rows 66 to 75 of the test matrix (docs/12 · The language of 0.2.1)."""

import json
import random
from pathlib import Path

from skein import Skein
from skein.builtin.rows import WRITE_REJECTED_ID
from skein.testing import run_feature
from tests.support.v021 import journal, project, write


def test_row_66_root_lines(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  START begin now\n  THEN work first\n    AS [first]\n  RUN [Next]\n"
        "  SCENARIO: Next\n    THEN work second\n      AS [second]\n",
    )
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.path == ("(root)", "Next")
    assert [e["line"] for e in run.executions][:2] == [2, 3]
    assert run.outputs("begin") == {"value": "now"}
    assert run.outputs("next.second") == {"value": "second"}


def test_row_67_continuation(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  THEN triage {input.issue}\n    for\n    {input.company}\n    AS [triaged]\n",
    )
    run = run_feature(path, {"issue": "login", "company": "Acme"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("triaged") == {"value": "Acme:login"}


def routes(first: str, second: str) -> str:
    return (
        "  GIVEN a flag {input.flag}\n"
        f"    ON [{first}]\n      GO to [First]\n"
        f"    ON [{second}]\n      GO to [Second]\n"
        "  THEN work main\n    AS [main]\n"
        "  SCENARIO: First\n    THEN work first\n      AS [one]\n"
        "  SCENARIO: Second\n    THEN work second\n      AS [two]\n"
    )


def test_row_68_routes_on_a_false_bool_and_on_a_value(tmp_path: Path) -> None:
    root = project(tmp_path)
    both = write(root, routes("!valid", "level = poor"), "both.feature")
    assert run_feature(both, {"flag": 0}, root=root).path == ("(root)", "First")
    swapped = write(root, routes("level = poor", "!valid"), "swapped.feature")
    assert run_feature(swapped, {"flag": 0}, root=root).path == ("(root)", "First")
    run = run_feature(swapped, {"flag": 1}, root=root)
    assert run.status == "passed" and run.path == ("(root)",)
    assert run.outputs("main") == {"value": "main"}


def test_row_69_an_outline_over_a_csv_input(tmp_path: Path) -> None:
    root = project(tmp_path)
    (root / "data").mkdir()
    (root / "data/tickets.csv").write_text("issue,company\nlogin,Acme\nrefund,Bolt\n")
    path = write(
        root,
        "  RUN [Per ticket]\n    AS [tickets]\n"
        "  SCENARIO OUTLINE: Per ticket\n"
        "    THEN triage {ticket.issue} for {ticket.company}\n      AS [triaged]\n"
        "    RETURN {triaged.value}\n\n    PER [ticket] IN {input.tickets}\n",
    )
    run = run_feature(path, {"tickets": "data/tickets.csv"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("tickets")["results"] == ["Acme:login", "Bolt:refund"]
    calls = [r for r in journal(run) if r["type"] == "call" and "item" in r]
    assert len(calls) == 2


def test_row_70_a_failed_pass(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  RUN [Each item]\n    AS [passes]\n"
        "  SCENARIO OUTLINE: Each item\n    THEN work {item}\n      AS [w]\n"
        "    RETURN {w.value}\n\n    PER [item] IN {input.items}\n",
    )
    run = run_feature(path, {"items": ["a", "bad", "c"]}, root=root)
    assert run.status == "passed", run.explain()
    passes = run.outputs("passes")
    assert passes == {"results": ["a", None, "c"], "failed": 1, "rejected": passes["rejected"]}
    assert passes["rejected"]["root"] == "run"
    assert passes["rejected"]["$file"].endswith("/files/rejected.jsonl")
    written = [r for r in journal(run) if r["type"] == "attempt.started"]
    assert [r["job"]["step"] for r in written].count(WRITE_REJECTED_ID) == 1
    [record] = [
        json.loads(x) for x in (run.dir / passes["rejected"]["$file"]).read_text().splitlines()
    ]
    assert (record["pass"], record["item"], record["reason"]) == (2, 1, "failed")


def test_row_71_scopes(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  RUN [A]\n    AS [ran_a]\n  RUN [B]\n    AS [ran_b]\n"
        "  SCENARIO: A\n    THEN work from-a\n      AS [answer]\n"
        "  SCENARIO: B\n    THEN work from-b\n      AS [answer]\n"
        "    THEN work {a.answer.value}+{answer.value}\n      AS [both]\n",
    )
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("b.both") == {"value": "from-a+from-b"}


def test_row_72_data_table(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  THEN take the table\n    | name | value |\n    | a    | 1     |\n    | b    | 2     |\n"
        "    AS [taken]\n",
    )
    run = run_feature(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("taken") == {"count": 2, "first": {"name": "a", "value": "1"}}


def test_row_73_rules(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, "  THEN rate {input.text}\n    AS [rated]\n")
    run = run_feature(path, {"text": "medium"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    assert run.failure.message == "level: not one of low, high"
    assert not any(r["type"] == "commit" for r in journal(run))
    assert run_feature(path, {"text": " HIGH "}, root=root).outputs("rated") == {"level": "high"}


def test_row_74_cache(tmp_path: Path) -> None:
    root = project(tmp_path)
    target = tmp_path / "calls.txt"
    path = write(root, f"  THEN note the call in {target}\n    AS [noted]\n")
    sk = Skein(root, runs=tmp_path / "runs")
    first = sk.run(path, executor="inline", cache=True)
    second = sk.run(path, executor="inline", cache=True)
    assert first.status == second.status == "passed", second.explain()
    assert target.read_text().splitlines() == ["call"]  # the second run did not call the step
    assert first.outputs("noted") == second.outputs("noted") == {"calls": 1}


def test_row_75_sample(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(
        root,
        "  RUN [Each item]\n    AS [passes]\n"
        "  SCENARIO OUTLINE: Each item\n    THEN work {item}\n      AS [w]\n"
        "    RETURN {w.value}\n\n    PER [item] IN {input.items}\n      SAMPLE 3\n",
    )
    items = [f"i{k}" for k in range(40)]
    first = run_feature(path, {"items": items}, root=root)
    second = run_feature(path, {"items": items}, root=root)
    expected = [items[k] for k in sorted(random.Random(0).sample(range(40), 3))]
    assert first.outputs("passes")["results"] == second.outputs("passes")["results"] == expected
