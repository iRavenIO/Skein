"""Stage 12, T12.6: every run writes one structured run log."""

import json
import shutil
from pathlib import Path

import pytest

from skein.api import Run
from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    clean_environment,
    run,
    set_environment,
    settings_project,
    write_settings,
)
from tests.support.resume import cut, resume
from tests.support.resume import records as journal
from tests.support.runlog import BASE_FIELDS, core_events, log_path, read_records

THREE = """
  SCENARIO: Main
    THEN count the notes 5
    THEN describe the notes hello
    THEN count the notes 7
      AS [second]
"""


def started(tmp_path: Path, body: str, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Run]:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    return root, run(root, feature(root, body))


def test_three_lines_give_ordered_records_with_every_base_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, result = started(tmp_path, THREE, monkeypatch)
    assert result.status == "passed", result.explain()
    path = log_path(root, result)
    found = read_records(path)
    assert all(set(r) == BASE_FIELDS for r in found)
    assert core_events(found) == [
        "run.started",
        *["step.started", "step.finished"] * 3,
        "run.finished",
    ]
    order = [(r["source"], r["event"]) for r in found if r["step"] != "describe_the_notes"]
    assert order[0] == ("core", "run.started") and order[-1] == ("core", "run.finished")
    first = [r for r in found if r["execution"] == 1]
    assert [r["event"] or r["source"] for r in first] == ["step.started", "driver", "step.finished"]
    finished = next(r for r in found if r["event"] == "step.finished")
    assert finished["fields"]["status"] == "ok" and "duration_ms" in finished["fields"]
    assert finished["fields"]["reason"] is None
    assert found[-1]["fields"] == {"status": "passed", "exit_status": 0}
    ids = [r["record_id"] for r in found if r["source"] == "core"]
    assert ids == [f"{result.id}/core/{n}" for n in range(1, len(ids) + 1)]
    assert len({r["record_id"] for r in found}) == len(found)
    assert result.dir is not None
    data = json.loads((result.dir / "run.json").read_text())
    assert data["log"] == f"logs/test/{result.id}.jsonl"


def test_run_and_each_frames_name_their_scenario_and_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = """
  SCENARIO: Main
    THEN list some numbers
    RUN [Each pass]
    RUN [Pass]
      AS [plain]
  SCENARIO: Pass
    THEN count the notes 1
  SCENARIO OUTLINE: Each pass
    RUN [Pass]
      AS [inner]

    PER [n] IN {list_some_numbers.numbers}
"""
    root, result = started(tmp_path, body, monkeypatch)
    assert result.status == "passed", result.explain()
    found = read_records(log_path(root, result))
    counts = [r for r in found if r["event"] == "step.started" and r["step"] == "count_the_notes"]
    assert [r["scenario"] for r in counts] == ["Pass", "Pass", "Pass"]
    frames = [r["frame"] for r in counts]
    assert frames == ["root/2.1", "root/2.2", "root"]  # the Each passes, then the plain Run
    main = next(r for r in found if r["step"] == "list_some_numbers")
    assert main["scenario"] == "Main" and main["frame"] == "root"


def test_a_retried_step_has_one_record_set_per_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, result = started(tmp_path, "\n  SCENARIO: Main\n    THEN flake once\n", monkeypatch)
    assert result.status == "passed", result.explain()
    found = read_records(log_path(root, result))
    assert [r["attempt"] for r in found if r["event"] == "step.started"] == [1, 2]
    finished = [r for r in found if r["event"] == "step.finished"]
    assert [r["fields"]["status"] for r in finished] == ["failed", "ok"]
    assert finished[0]["fields"]["reason"] == "error"
    mine = [r for r in found if r["source"] == "step"]
    assert [r["attempt"] for r in mine] == [1, 2]
    assert [r["record_id"] for r in mine] == [f"{result.id}/1/run/1/1", f"{result.id}/1/run/2/1"]


def test_a_crash_between_the_copy_and_step_finished_duplicates_and_loses_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, result = started(tmp_path, THREE, monkeypatch)
    path = log_path(root, result)
    before = read_records(path)
    every = journal(result)
    last = max(i for i, r in enumerate(every) if r["type"] == "attempt.finished")
    cut(result, last)  # the engine died after copying the job's records
    resumed = resume(root, result)
    assert resumed.status == "passed", resumed.explain()
    after = read_records(path)
    assert after[: len(before)] == before  # nothing lost, nothing rewritten
    ids = [r["record_id"] for r in after if r["source"] != "core"]
    duplicated = {i for i in ids if ids.count(i) > 1}
    assert duplicated and all(i.startswith(f"{result.id}/3/") for i in duplicated)
    core = [r["record_id"] for r in after if r["source"] == "core"]
    assert len(core) == len(set(core))  # core records stay unique across a resume
    assert "run.resumed" in core_events(after)


def test_dir_level_and_fields_come_from_the_service_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    write_settings(root, "log", "dir: out/log\nfields:\n  team: platform\n", "services")
    result = run(root, feature(root, THREE))
    assert result.status == "passed", result.explain()
    found = read_records(log_path(root, result, folder="out/log"))
    assert not (root / "logs").exists()
    assert found and all(r["fields"]["team"] == "platform" for r in found)
    assert {r["source"] for r in found} == {"core", "step", "driver"}


def test_the_level_applies_to_every_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    write_settings(root, "log", "level: warning\n", "services")
    result = run(root, feature(root, THREE))
    assert result.status == "passed"
    assert not log_path(root, result).exists() or read_records(log_path(root, result)) == []


SINK = """
import json
from pathlib import Path


class Tally:
    def __init__(self, path, settings):
        self.path, self.settings = Path(path), settings
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lines = 0

    def write(self, record):
        self.lines += 1
        with self.path.with_suffix(".tally").open("a") as stream:
            stream.write(record["event"] or record["source"])
            stream.write("\\n")

    def close(self):
        pass
"""


def test_a_custom_sink_receives_every_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    (root / "steps/tally.py").write_text(SINK)
    write_settings(root, "log", 'sink: "tally:Tally"\n', "services")
    monkeypatch.syspath_prepend(str(root / "steps"))
    result = run(root, feature(root, THREE))
    assert result.status == "passed", result.explain()
    tally = log_path(root, result).with_suffix(".tally").read_text().split()
    assert tally[0] == "run.started" and tally[-1] == "run.finished" and "driver" in tally


def test_a_sink_that_is_not_a_log_sink_is_c005(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    (root / "steps/tallyless.py").write_text("class Tally:\n    pass\n")
    write_settings(root, "log", 'sink: "tallyless:Tally"\n', "services")
    monkeypatch.syspath_prepend(str(root / "steps"))
    result = run(root, feature(root, THREE))
    assert (result.status, result.exit_status) == ("invalid", 2)
    assert [p.code for p in result.problems] == ["C005"]
    assert "services/log.yaml" in str(result.problems[0].location)


def test_features_in_folders_log_to_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    nested = root / "features/ops/deploy.feature"
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_text("FEATURE: Deploy\n" + THREE)
    result = run(root, nested)
    assert result.status == "passed", result.explain()
    path = log_path(root, result, feature="ops/deploy")
    assert path.exists() and all(r["feature"] == "ops/deploy" for r in read_records(path))
    shutil.rmtree(root / "logs")


def test_a_dry_run_skip_writes_only_step_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    from skein import Skein

    body = "\n  SCENARIO: Main\n    THEN remember a note hi\n    THEN count the notes 5\n"
    result = Skein(root, runs=root.parent / "runs").run(
        feature(root, body), executor="inline", dry_run=True
    )
    found = read_records(log_path(root, result))
    skipped = [r for r in found if r["fields"].get("status") == "skipped"]
    assert skipped and all(r["event"] == "step.finished" for r in skipped)
    assert [r["step"] for r in skipped] == ["remember_a_note"]
    started = [r["step"] for r in found if r["event"] == "step.started"]
    assert started == ["count_the_notes"]
