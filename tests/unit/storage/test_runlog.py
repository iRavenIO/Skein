"""T12.6: the run-log writer and its default sink."""

import json
from pathlib import Path
from typing import Any

from skein.storage.runlog import JsonlSink, RunLog, core_count
from skein.storage.store import DirectoryStore
from tests.support.runlog import BASE_FIELDS


class Collect:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self.closed = False

    def write(self, record: dict[str, Any]) -> None:
        self.records.append(record)

    def close(self) -> None:
        self.closed = True


def log(sink: Collect, **options: Any) -> RunLog:
    return RunLog(sink, "run-1", lambda record: record, feature="ops/deploy", **options)


def test_jsonl_sink_appends_one_line_per_record_and_makes_folders(tmp_path: Path) -> None:
    path = tmp_path / "logs/a/run.jsonl"
    sink = JsonlSink(path)
    sink.write({"a": 1})
    assert json.loads(path.read_text()) == {"a": 1}  # flushed before close
    sink.close()
    again = JsonlSink(path)
    again.write({"b": "é"})
    again.close()
    assert [json.loads(line) for line in path.read_text().splitlines()] == [{"a": 1}, {"b": "é"}]


def test_a_core_record_has_every_base_field() -> None:
    sink = Collect()
    log(sink).core("run.started", status="x")
    [record] = sink.records
    assert set(record) == BASE_FIELDS
    assert record["source"] == "core" and record["event"] == "run.started"
    assert record["feature"] == "ops/deploy" and record["run_id"] == "run-1"
    assert record["record_id"] == "run-1/core/1" and record["fields"] == {"status": "x"}
    assert record["scenario"] is None and record["driver"] is None


def test_the_counter_goes_on_from_the_records_already_written() -> None:
    sink = Collect()
    run_log = log(sink, counted=4)
    run_log.core("run.resumed")
    assert sink.records[0]["record_id"] == "run-1/core/5"


def test_context_fills_base_fields_and_cannot_replace_fields() -> None:
    sink = Collect()
    log(sink).core("step.started", context={"scenario": "Main", "line": 4, "fields": {"x": 1}})
    [record] = sink.records
    assert record["scenario"] == "Main" and record["line"] == 4 and record["fields"] == {}


def test_the_level_filters_core_records_and_static_fields_are_added() -> None:
    sink = Collect()
    run_log = log(sink, level="warning", static={"team": "platform"})
    run_log.core("log", "quiet", level="info")
    run_log.core("log", "loud", level="error", n=1)
    [record] = sink.records
    assert record["message"] == "loud" and record["fields"] == {"team": "platform", "n": 1}
    assert record["record_id"] == "run-1/core/1"  # a dropped record takes no number


def test_masking_is_applied_to_every_record() -> None:
    sink = Collect()
    run_log = RunLog(sink, "run-1", lambda r: json.loads(json.dumps(r).replace("hunter2", "***")))
    run_log.core("log", "password hunter2", key="hunter2")
    assert sink.records[0]["message"] == "password ***"
    assert sink.records[0]["fields"] == {"key": "***"}


def test_copy_job_appends_records_in_order_and_adds_static_fields(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path / "run")
    lines = [
        json.dumps({"message": "a", "fields": {"k": 1}}),
        "not json",
        json.dumps({"message": "b"}),
        json.dumps([1]),
    ]
    store.write_bytes("steps/0001-x/attempt-1/step.jsonl", ("\n".join(lines) + "\n").encode())
    sink = Collect()
    run_log = log(sink, static={"team": "t", "k": 0})
    run_log.copy_job(store, "steps/0001-x/attempt-1/step.jsonl")
    run_log.copy_job(store, "steps/0002-missing/attempt-1/step.jsonl")  # no file: nothing
    assert [r["message"] for r in sink.records] == ["a", "b"]
    assert sink.records[0]["fields"] == {"team": "t", "k": 1}  # the record's own field wins
    assert sink.records[1]["fields"] == {"team": "t", "k": 0}


def test_core_count_counts_only_core_records(tmp_path: Path) -> None:
    path = tmp_path / "x.jsonl"
    assert core_count(path) == 0
    path.write_text('{"source": "core"}\n{"source": "step"}\nbroken\n{"source": "core"}\n')
    assert core_count(path) == 2


def test_close_closes_the_sink() -> None:
    sink = Collect()
    log(sink).close()
    assert sink.closed
