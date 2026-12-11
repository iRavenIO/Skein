# skein: no-migrate  (the samples below are features in the syntax of 0.2.0)
"""scripts/migrate_features.py: the syntax of 0.2.0 to that of 0.2.1 (T13.6)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[3] / "scripts/migrate_features.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migrate_features", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["migrate_features"] = module
    spec.loader.exec_module(module)
    return module


migrate = load()


def convert(text: str) -> str:
    report = migrate.Report()
    result: str = migrate.convert_text(text, report)
    assert report.problems == [], report.problems
    return result


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Feature: F\n", "FEATURE: F\n"),
        ("  Background:\n", "  BACKGROUND:\n"),
        ("  Scenario: S\n", "  SCENARIO: S\n"),
        ("    When a thing\n", "    START a thing\n"),
        ("    Then do it\n", "    THEN do it\n"),
        ("    And more\n", "    AND more\n"),
        ("    But less\n", "    BUT less\n"),
        ("    Wait for it\n", "    WAIT for it\n"),
        ("    Watch every step\n", "    WATCH every step\n"),
        ("      As: x\n", "      AS [x]\n"),
        ("      Retry 5 times every 10 s\n", "      RETRY 5 TIMES EVERY 10 s\n"),
        ("      Timeout 2 h\n", "      TIMEOUT 2 h\n"),
        ("      With a = b\n", "      WITH a = b\n"),
        ("      On 2 go to: S\n", "      ON [2]\n        GO to [S]\n"),
        ("      On high_risk go to: S\n", "      ON [high_risk]\n        GO to [S]\n"),
        ("      On out is v go to: S\n", "      ON [out = v]\n        GO to [S]\n"),
        ("      On out is not v go to: S\n", "      ON [out != v]\n        GO to [S]\n"),
        ("      On total < 60 go to: S\n", "      ON [total < 60]\n        GO to [S]\n"),
        (
            "      On names contains a go to: S\n",
            "      ON [names contains a]\n        GO to [S]\n",
        ),
        ("      On fail go to: S\n", "      ON [failed]\n        GO to [S]\n"),
        (
            "      On ok is true go to: S, at most 3 times\n",
            "      ON [ok = true]\n        GO to [S] AT MOST 3 TIMES\n",
        ),
        ("    Go to: S\n", "    GO to [S]\n"),
        ('    Run "S"\n', "    RUN [S]\n"),
        ("    Return {r}\n", "    RETURN {r}\n"),
        ('    Fail with "r"\n', '    FAIL with "r"\n'),
    ],
)
def test_every_row_of_the_migration_table(old: str, new: str) -> None:
    assert convert(old) == new


def test_background_on_fail() -> None:
    assert convert("  Background:\n    On fail go to: R\n") == (
        "  BACKGROUND:\n    ON [failed]\n      GO to [R]\n"
    )


def test_doc_strings_are_text() -> None:
    text = '    Then judge\n      """\n      Then is text.\n      On fail go to: S\n      """\n'
    assert convert(text) == text.replace("    Then judge", "    THEN judge")


OLD = """\
Feature: F
  Scenario: Main
    Each x in {{input.items}} run "Pass"
      As: passes
{extra}
  Scenario: Pass
    Then work {{each.x}}
    Return {{work.value}}
"""


def test_each_becomes_run_and_an_outline_that_stops_on_failure() -> None:
    new = convert(OLD.format(extra=""))
    assert new == (
        "FEATURE: F\n  SCENARIO: Main\n    RUN [Pass]\n      AS [passes]\n\n"
        "  SCENARIO OUTLINE: Pass\n    THEN work {x}\n    RETURN {work.value}\n\n"
        "    PER [x] IN {input.items}\n      STOP ON FAILURE\n"
    )


def test_keep_going_and_batches_and_chunks_move_to_per() -> None:
    new = convert(OLD.format(extra="      Keep going\n      In batches of 500"))
    assert "      STOP ON FAILURE" not in new and "Keep going" not in new
    assert "    PER [x] IN {input.items}\n      IN BATCHES OF 500\n" in new
    chunks = convert(OLD.format(extra="      In chunks of 64 MB"))
    assert "      IN CHUNKS OF 64 MB\n      STOP ON FAILURE\n" in chunks


def test_a_call_without_as_keeps_the_default_name_of_0_2_0() -> None:
    text = 'Feature: F\n  Scenario: Main\n    Each x in {input.items} run "Score one check"\n'
    text += "  Scenario: Score one check\n    Then s {each.x}\n"
    assert "    RUN [Score one check]\n      AS [score_one_check]\n" in convert(text)


def test_a_scenario_run_elsewhere_too_is_reported_and_left() -> None:
    text = OLD.format(extra="") + '  Scenario: Other\n    Run "Pass"\n'
    report = migrate.Report()
    result = migrate.convert_text(text, report)
    assert [line for line, _ in report.problems] == [3]
    assert 'Each x in {input.items} run "Pass"' in result
    assert "SCENARIO OUTLINE" not in result


def test_two_each_lines_over_one_scenario_are_reported(tmp_path: Path) -> None:
    path = tmp_path / "a.feature"
    path.write_text(
        'Feature: F\n  Scenario: Main\n    Each x in {a.b} run "P"\n    Each y in {a.c} run "P"\n'
        "  Scenario: P\n    Then t\n"
    )
    assert migrate.main([str(path)]) == 1


PYTHON = '''\
import pytest

TEXT = """
Feature: F
  Scenario: Main
    Then work
      As: x
"""
LINE = (
    "Feature: F\\n  Scenario: S\\n    Then x\\n      On 2 go to: T\\n"
    "  Scenario: T\\n    Then y\\n"
)
NOTE = "Thenceforth, a sentence that is no step line"
CODE = {"keyword": "Then", "scenario": "Scenarios"}
EXAMPLE = "Then example"


def test_it() -> None:
    assert LINE
'''


def test_python_files_change_only_inside_feature_strings(tmp_path: Path) -> None:
    path = tmp_path / "test_x.py"
    path.write_text(PYTHON)
    changed, report = migrate.migrate_file(path)
    assert changed and report.problems == []
    new = path.read_text()
    assert "FEATURE: F\n  SCENARIO: Main\n    THEN work\n      AS [x]\n" in new
    assert (
        '"FEATURE: F\\n  SCENARIO: S\\n    THEN x\\n      ON [2]\\n        GO to [T]\\n"\n'
        '    "  SCENARIO: T\\n    THEN y\\n"' in new
    )
    assert 'EXAMPLE = "THEN example"' in new
    # Python code, and strings that are no feature text, stay as they were.
    assert 'NOTE = "Thenceforth, a sentence that is no step line"' in new
    assert 'CODE = {"keyword": "Then", "scenario": "Scenarios"}' in new
    assert "import pytest" in new and "def test_it() -> None:" in new


def test_running_twice_changes_nothing_the_second_time(tmp_path: Path) -> None:
    feature = tmp_path / "a.feature"
    feature.write_text(OLD.format(extra="      In batches of 5"))
    code = tmp_path / "test_x.py"
    code.write_text(PYTHON)
    doc = tmp_path / "doc.md"
    doc.write_text("Text\n\n```gherkin\nFeature: F\n  Scenario: S\n    Then x\n```\n")
    assert migrate.main([str(tmp_path)]) == 0
    first = [p.read_text() for p in (feature, code, doc)]
    assert migrate.main([str(tmp_path)]) == 0
    assert [p.read_text() for p in (feature, code, doc)] == first
    assert "```gherkin\nFEATURE: F\n  SCENARIO: S\n    THEN x\n```" in first[2]


def test_a_file_that_keeps_the_old_syntax_on_purpose_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "test_old.py"
    path.write_text('# skein: no-migrate\nOLD = "Feature: F\\n  Scenario: S\\n    Then x\\n"\n')
    changed, _ = migrate.migrate_file(path)
    assert not changed and "Feature: F" in path.read_text()
