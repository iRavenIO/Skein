"""Stage 13, T13.9: an outline over a list file, indexed by a job; row fields."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein.builtin.rows import INDEX_ROWS_ID
from skein.testing import plan_flow, run_flow
from tests.support.resume import allow_changed_inputs, cut, records, resume
from tests.support.v021 import journal, project, write

ISSUES = [
    {"issue": "login fails", "company": "Acme"},
    {"issue": "slow page", "company": "Bolt"},
    {"issue": "refund", "company": "Cube"},
]
CSV = "issue,company\n" + "".join(f"{r['issue']},{r['company']}\n" for r in ISSUES)

BODY = (
    "    THEN triage {ticket.issue} for {ticket.company}\n      AS [triaged]\n"
    "    RETURN {triaged.value}\n"
)


def outline(body: str = BODY, subs: str = "") -> str:
    return (
        "  RUN [Per ticket]\n    AS [tickets]\n"
        f"\n  SCENARIO OUTLINE: Per ticket\n{body}\n    PER [ticket] IN {{input.tickets}}\n{subs}"
    )


def prepared(tmp_path: Path, name: str, text: str) -> Path:
    root = project(tmp_path)
    (root / "data").mkdir()
    (root / "data" / name).write_text(text)
    return root


EXPECTED = ["Acme:login fails", "Bolt:slow page", "Cube:refund"]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("t.csv", CSV),
        ("t.tsv", CSV.replace(",", "\t")),
        ("t.jsonl", "".join(json.dumps(r) + "\n" for r in ISSUES)),
        ("t.json", json.dumps(ISSUES)),
        ("t.yaml", "".join(f"- issue: {r['issue']}\n  company: {r['company']}\n" for r in ISSUES)),
    ],
)
def test_an_outline_over_a_list_file_reads_fields_in_the_worker(
    tmp_path: Path, name: str, text: str
) -> None:
    root = prepared(tmp_path, name, text)
    run = run_flow(write(root, outline()), {"tickets": f"data/{name}"}, root=root)
    assert run.status == "passed", run.explain()
    passes = run.outputs("tickets")
    assert passes["results"] == EXPECTED and passes["failed"] == 0
    assert passes["rows"]["count"] == 3
    jobs = [r for r in journal(run) if r["type"] == "attempt.started"]
    assert [r["job"]["step"] == INDEX_ROWS_ID for r in jobs][:1] == [True]
    # The context holds the rows by reference: a path, an offsets file, a count.
    assert set(passes["rows"]) >= {"source", "index", "count", "format", "sha256", "header"}


def test_text_rows_are_lines(tmp_path: Path) -> None:
    root = prepared(tmp_path, "t.txt", "one\ntwo\n")
    body = "    THEN work {ticket}\n      AS [w]\n    RETURN {w.value}\n"
    run = run_flow(write(root, outline(body)), {"tickets": "data/t.txt"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("tickets")["results"] == ["one", "two"]


def test_the_whole_row_is_a_dict(tmp_path: Path) -> None:
    root = prepared(tmp_path, "t.csv", CSV)
    body = "    THEN show the row {ticket}\n      AS [shown]\n    RETURN {shown.row}\n"
    run = run_flow(write(root, outline(body)), {"tickets": "data/t.csv"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("tickets")["results"] == ISSUES


def test_a_missing_column_fails_before_any_pass_naming_the_column_and_the_line(
    tmp_path: Path,
) -> None:
    root = prepared(tmp_path, "t.csv", "issue,name\nlogin,Acme\n")
    run = run_flow(write(root, outline()), {"tickets": "data/t.csv"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None
    message = run.failure.message or ""
    assert "no column company" in message and "test.skein:" in message
    assert not any(r["type"] == "call" and "item" in r for r in journal(run))


def test_a_malformed_csv_record_fails_the_run_line(tmp_path: Path) -> None:
    root = prepared(tmp_path, "t.csv", 'issue,company\na,b\n"two\nlines,c\n')
    run = run_flow(write(root, outline()), {"tickets": "data/t.csv"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and "line 3" in (run.failure.message or "")


def test_row_fields_elsewhere_than_in_a_step_are_d013_and_d014(tmp_path: Path) -> None:
    root = prepared(tmp_path, "t.csv", CSV)
    inputs = {"tickets": "data/t.csv"}

    def codes(body: str, subs: str = "") -> list[str]:
        found = plan_flow(write(root, outline(body, subs)), inputs, root=root)
        return sorted(p.code for p in found)

    assert codes("    THEN work about {ticket.issue}!\n      AS [w]\n") == []  # since 0.4.0
    assert codes("    THEN work {ticket.issue}\n      AS [w]\n    RETURN {ticket.issue}\n") == [
        "D013"
    ]
    assert codes(BODY, "      IN BATCHES OF 2\n") == ["D014", "D014"]
    assert codes(BODY) == []


def test_batches_give_slices(tmp_path: Path) -> None:
    root = prepared(tmp_path, "t.csv", "n\n" + "".join(f"{k}\n" for k in range(25)))
    body = "    THEN show the slice {ticket}\n      AS [shown]\n    RETURN {shown.start}\n"
    text = outline(body, "      IN BATCHES OF 10\n")
    run = run_flow(write(root, text), {"tickets": "data/t.csv"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("tickets")["results"] == [0, 10, 20]


def test_resume_reads_the_same_snapshot_when_the_original_changed(tmp_path: Path) -> None:
    root = prepared(tmp_path, "t.csv", CSV)
    allow_changed_inputs(root)
    run = run_flow(write(root, outline()), {"tickets": "data/t.csv"}, root=root)
    assert run.status == "passed", run.explain()
    every = records(run)
    third = next(i for i, r in enumerate(every) if r["type"] == "call" and r.get("item") == 2)
    attempt = next(i for i in range(third, len(every)) if every[i]["type"] == "attempt.started")
    cut(run, attempt + 1)
    (root / "data/t.csv").write_text("issue,company\nchanged,Zed\nchanged,Zed\nchanged,Zed\n")
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    results: list[Any] = resumed.outputs("tickets")["results"]
    assert results == EXPECTED


def test_a_row_field_in_a_return_that_the_planner_could_not_see_fails_the_line(
    tmp_path: Path,
) -> None:
    # The source is known only at run time (a RETURN value), so D013 cannot be reported at
    # plan time; the engine still never reads the row, and the line fails with the reason.
    root = prepared(tmp_path, "t.csv", CSV)
    body = (
        "  RUN [Source]\n    AS [made]\n  RUN [Per ticket]\n    AS [tickets]\n"
        "  SCENARIO: Source\n    RETURN {input.tickets}\n"
        "  SCENARIO OUTLINE: Per ticket\n    THEN work {ticket.issue}\n      AS [w]\n"
        "    RETURN {ticket.issue}\n    PER [ticket] IN {made.value}\n      STOP ON FAILURE\n"
    )
    run = run_flow(write(root, body), {"tickets": "data/t.csv"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    assert "only fill a parameter" in (run.failure.message or "")
