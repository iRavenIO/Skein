"""Stage 13, T13.8: RUN of an outline, rejected passes, pass records, resume."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein.builtin.rows import WRITE_REJECTED_ID
from skein.testing import run_flow
from tests.support.resume import cut, records, resume
from tests.support.rows import STEPS as ROW_STEPS
from tests.support.v021 import journal, project, write

BODY = "    THEN work {item}\n      AS [echoed]\n    RETURN {echoed.value}\n"


def outline(per: str = "PER [item] IN {input.items}", subs: str = "", body: str = BODY) -> str:
    return (
        "  RUN [Each item]\n    AS [passes]\n"
        f"\n  SCENARIO OUTLINE: Each item\n{body}\n    {per}\n{subs}"
    )


def started(tmp_path: Path, body: str, inputs: dict[str, Any], **options: Any) -> tuple[Path, Any]:
    root = project(tmp_path, ROW_STEPS)
    return root, run_flow(write(root, body), inputs, root=root, **options)


def rejected_records(root: Path, run: Any) -> list[dict[str, Any]]:
    file = run.outputs("passes")["rejected"]
    assert file["root"] == "run"
    return [json.loads(x) for x in (run.dir / file["$file"]).read_text().splitlines()]


def test_an_outline_over_a_list(tmp_path: Path) -> None:
    _, run = started(tmp_path, outline(), {"items": ["a", "b", "c"]})
    assert run.status == "passed", run.explain()
    assert run.outputs("passes") == {"results": ["a", "b", "c"], "failed": 0, "rejected": None}
    assert run.path == ("(root)", "Each item", "Each item", "Each item")


def test_an_outline_over_a_rows_value_with_and_without_batches(tmp_path: Path) -> None:
    setup = "  THEN index 5 test rows\n"
    body = "    THEN read the slice {item}\n    RETURN {read_the_slice.ids}\n"
    plain = outline("PER [item] IN {index_test_rows.rows}", body=body)
    _, run = started(tmp_path / "a", setup + plain, {})
    assert run.status == "passed", run.explain()
    assert run.outputs("passes")["results"] == [[0], [1], [2], [3], [4]]
    batched = outline("PER [item] IN {index_test_rows.rows}", "      IN BATCHES OF 2\n", body=body)
    _, run = started(tmp_path / "b", setup + batched, {})
    assert run.outputs("passes")["results"] == [[0, 1], [2, 3], [4]]


def test_an_outline_over_bytes(tmp_path: Path) -> None:
    root = project(tmp_path, ROW_STEPS)
    (root / "data").mkdir()
    (root / "data/x.bin").write_bytes(bytes(range(100)))
    body = "    THEN hash the chunk {item}\n    RETURN {hash_chunk.hash}\n"
    text = outline("PER [item] IN {input.file}", "      IN CHUNKS OF 40 B\n", body)
    run = run_flow(write(root, text), {"file": "data/x.bin"}, root=root)
    assert run.status == "passed", run.explain()
    assert len(run.outputs("passes")["results"]) == 3


def test_a_failed_pass_is_recorded_by_a_job_and_the_next_pass_runs(tmp_path: Path) -> None:
    root, run = started(tmp_path, outline(), {"items": ["a", "bad", "c", "bad2"]})
    assert run.status == "passed", run.explain()
    passes = run.outputs("passes")
    assert passes == {
        "results": ["a", None, "c", None],
        "failed": 2,
        "rejected": passes["rejected"],
    }
    assert passes["rejected"]["root"] == "run"
    assert passes["rejected"]["$file"].endswith("/files/rejected.jsonl")
    found = rejected_records(root, run)
    assert [(r["pass"], r["item"], r["reason"], r["step"]) for r in found] == [
        (2, 1, "failed", "echoed"),
        (4, 3, "failed", "echoed"),
    ]
    assert found[0]["message"] == "bad text bad"
    # The engine wrote no data: the file is the output of a job of WriteRejected, in its workdir.
    jobs = [r for r in journal(run) if r["type"] == "attempt.started"]
    writers = [r for r in jobs if r["job"]["step"] == WRITE_REJECTED_ID]
    assert len(writers) == 1
    workdir = writers[0]["job"]["workdir"]
    assert passes["rejected"]["$file"].startswith(workdir)
    assert (run.dir / passes["rejected"]["$file"]).read_text().count("\n") == 2


def test_no_failed_pass_means_no_rejected_file_and_no_job(tmp_path: Path) -> None:
    _, run = started(tmp_path, outline(), {"items": ["a", "b"]})
    assert run.outputs("passes")["rejected"] is None
    assert all(
        r["job"]["step"] != WRITE_REJECTED_ID
        for r in journal(run)
        if r["type"] == "attempt.started"
    )


def test_stop_on_failure_fails_the_run_line_and_no_later_pass_runs(tmp_path: Path) -> None:
    _, run = started(
        tmp_path, outline(subs="      STOP ON FAILURE\n"), {"items": ["a", "bad", "c"]}
    )
    assert run.status == "failed"
    assert run.failure is not None and "pass 2, item index 1" in (run.failure.message or "")
    assert sum(1 for r in journal(run) if r["type"] == "call" and "item" in r) == 2
    assert all(
        r["job"]["step"] != WRITE_REJECTED_ID
        for r in journal(run)
        if r["type"] == "attempt.started"
    )


@pytest.mark.own_executor
def test_a_failing_write_rejected_job_fails_the_run_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skein.builtin import rows

    def broken(self: Any, ctx: Any, records: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(rows.WriteRejected, "run", broken)
    _, run = started(tmp_path, outline(), {"items": ["a", "bad"]})
    assert run.status == "failed", run.explain()
    assert run.failure is not None and "disk full" in (run.failure.message or "")
    assert run.failure.step == "passes"


def test_resume_after_a_crash_in_the_middle_of_pass_2(tmp_path: Path) -> None:
    root, run = started(tmp_path, outline(), {"items": ["a", "bad", "c"]})
    every = records(run)
    call = next(i for i, r in enumerate(every) if r["type"] == "call" and r.get("item") == 1)
    attempt = next(i for i in range(call, len(every)) if every[i]["type"] == "attempt.started")
    cut(run, attempt + 1)
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    passes = resumed.outputs("passes")
    assert passes == {"results": ["a", None, "c"], "failed": 1, "rejected": passes["rejected"]}
    assert passes["rejected"]["root"] == "run"
    assert passes["rejected"]["$file"].endswith("/files/rejected.jsonl")
    assert [r["item"] for r in records(resumed) if r["type"] == "call" and "item" in r] == [0, 1, 2]
    again = [
        json.loads(x) for x in (resumed.dir / passes["rejected"]["$file"]).read_text().splitlines()
    ]
    assert [(r["pass"], r["item"]) for r in again] == [(2, 1)]


def test_a_failed_pass_survives_a_resume_after_it(tmp_path: Path) -> None:
    root, run = started(tmp_path, outline(), {"items": ["bad", "b", "c"]})
    every = records(run)
    last_return = max(i for i, r in enumerate(every) if r["type"] == "return")
    cut(run, last_return)  # the engine died after pass 2 returned, before pass 3
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    found = [
        json.loads(x)
        for x in (resumed.dir / resumed.outputs("passes")["rejected"]["$file"])
        .read_text()
        .splitlines()
    ]
    assert [(r["pass"], r["item"], r["reason"]) for r in found] == [(1, 0, "failed")]


def test_the_run_log_has_a_record_per_pass(tmp_path: Path) -> None:
    root, run = started(tmp_path, outline(), {"items": ["a", "bad", "c"]})
    [logfile] = list((Path(run.dir).parent / "logs").rglob("*.jsonl"))
    found = [json.loads(x) for x in logfile.read_text().splitlines()]
    passes = [r for r in found if r["event"] == "pass.finished"]
    assert [(r["fields"]["pass"], r["fields"]["item"], r["fields"]["status"]) for r in passes] == [
        (1, 0, "passed"),
        (2, 1, "failed"),
        (3, 2, "passed"),
    ]
    assert all(r["fields"]["path"] == ["Each item"] for r in passes)
    assert all(r["fields"]["line"] == passes[0]["fields"]["line"] for r in passes)
