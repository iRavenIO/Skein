"""Every record of the journal names its branch (docs/03 · Branches)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.storage.journal import Journal, JournalError, branch_of
from tests.support.v021 import journal, project, write


def test_a_record_names_the_branch(tmp_path: Path) -> None:
    log = Journal(tmp_path / "journal.jsonl")
    log.append("run.started")
    log.branch = "12:3"
    log.append("line.started", line=4)
    records = list(log.read())
    assert [branch_of(record) for record in records] == ["root", "12:3"]
    assert records[1]["branch"] == "12:3"


def test_a_record_of_an_older_version_is_of_the_main_branch() -> None:
    assert branch_of({"type": "line.started"}) == "root"


def test_a_long_journal_is_not_read_again_for_a_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "journal.jsonl"
    log = Journal(file)
    log.append("run.started", inputs={"text": "é" * 5000})
    with file.open("ab") as stream:  # what a crash can leave
        stream.write(b'{"seq": 2, "ty')
    log.append("run.resumed")
    assert [record["type"] for record in Journal(file).read()] == ["run.started", "run.resumed"]
    file.write_bytes(b"cut")
    Journal(file).append("run.started")
    assert json.loads(file.read_text())["type"] == "run.started"


def test_the_engine_and_the_jobs_name_the_branch(tmp_path: Path) -> None:
    root = project(tmp_path)
    run = Skein(root).run(write(root, "  THEN work {input.a}\n"), {"a": "x"})
    assert run.dir is not None, run.explain()
    assert {record["branch"] for record in journal(run)} == {"root"}
    job = json.loads(next(run.dir.glob("steps/*/attempt-1/job.json")).read_text())
    assert job["branch"] == "root"


def test_the_field_cannot_be_given(tmp_path: Path) -> None:
    with pytest.raises((ValueError, JournalError)):
        Journal(tmp_path / "journal.jsonl").append("run.started", branch="x")
