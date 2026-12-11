from dataclasses import replace
from pathlib import Path

from skein.planner.lock import check_lock, entries_of, pattern_hash, read_lock, write_lock
from tests.unit.planner.helpers import build

FEATURE = "FEATURE: Lock\n  SCENARIO: Main\n    THEN collect\n    THEN assign\n"
PATH = "features/lock.feature"


def test_a_lock_records_the_step_of_every_line(tmp_path: Path) -> None:
    graph, plan = build(FEATURE)
    entries = entries_of(graph.lines, plan.steps)
    assert set(entries) == {"3", "4"}
    assert entries["3"] == {
        "step": "steps:collect",
        "hash": pattern_hash(plan.steps["steps:collect"]),
    }
    written = write_lock(tmp_path, PATH, entries)
    assert written.name == "skein.lock"
    assert read_lock(tmp_path) == {PATH: entries}
    assert check_lock(tmp_path, PATH, graph.lines, plan.steps) == []


def test_a_changed_step_or_pattern_is_reported(tmp_path: Path) -> None:
    graph, plan = build(FEATURE)
    write_lock(tmp_path, PATH, entries_of(graph.lines, plan.steps))
    collect = plan.steps["steps:collect"]
    other = {**plan.steps, "steps:collect": replace(collect, id="package.steps:collect")}
    problems = check_lock(tmp_path, PATH, graph.lines, other)
    assert [p.code for p in problems] == ["P023"]
    location = problems[0].location
    assert location is not None
    assert "another step" in problems[0].message and location.line == 3
    assert problems[0].hint == "Check the change, then accept it with skein plan --lock."
    reworded = {**plan.steps, "steps:collect": replace(collect, pattern="collect everything")}
    assert "a changed pattern" in check_lock(tmp_path, PATH, graph.lines, reworded)[0].message


def test_other_features_are_kept_and_an_unlocked_one_is_free(tmp_path: Path) -> None:
    graph, plan = build(FEATURE)
    write_lock(tmp_path, PATH, entries_of(graph.lines, plan.steps))
    write_lock(tmp_path, "features/other.feature", {"7": {"step": "steps:x", "hash": "abc"}})
    lock = read_lock(tmp_path)
    assert set(lock) == {PATH, "features/other.feature"}
    assert lock[PATH]["4"]["step"] == "steps:assign"
    assert check_lock(tmp_path, "features/missing.feature", graph.lines, plan.steps) == []
    assert check_lock(tmp_path / "empty", PATH, graph.lines, plan.steps) == []


def test_the_hash_follows_the_sentence_a_step_answers() -> None:
    _, plan = build(FEATURE)
    collect = plan.steps["steps:collect"]
    assert pattern_hash(collect) == pattern_hash(replace(collect, id="other:collect"))
    assert pattern_hash(collect) != pattern_hash(replace(collect, pattern="collect all"))
    assert pattern_hash(collect) != pattern_hash(replace(collect, keyword="Wait"))
