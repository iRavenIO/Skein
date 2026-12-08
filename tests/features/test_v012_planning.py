"""Stage 11, T11.2: the sub-lines of Each and the types of its source, planned and at run time."""

from pathlib import Path

import pytest

from skein.testing import plan_feature, run_feature
from tests.features.support import feature
from tests.support.rows import large_project

PASS = """
  Scenario: Pass
    Then take the number 1
"""


def codes(root: Path, body: str, inputs: dict[str, object] | None = None) -> list[tuple[str, int]]:
    problems = plan_feature(feature(root, body), inputs or {}, root=root)
    return sorted((p.code, p.location.line if p.location else 0) for p in problems)


def test_every_problem_with_its_location(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    body = """
  Scenario: Main
    Then index 3 test rows
    Then take the number 1
      In batches of 5
    Each x in {index_test_rows.rows} run "Pass"
      As: a
    Each x in {index_test_rows.rows} run "Pass"
      As: b
      In chunks of 1 MB
    Each x in {take_the_number.n} run "Pass"
      As: c
    Each x in {index_test_rows.rows} run "Pass"
      As: d
      In batches of 0
    Each x in {index_test_rows.rows} run "Pass"
      As: e
      In batches of 2
""" + PASS.replace("Then take the number 1", "Then read the chunk {each.x}")
    assert codes(root, body) == [
        ("D004", 12),  # an int is not a source
        ("D004", 22),  # {each.x} passes slices (or ints), not chunks
        ("S034", 6),  # In batches of under a Then line
        ("S038", 9),  # chunks over rows
        ("S038", 16),  # a batch of 0
        ("S039", 7),  # rows without a batch
        ("S039", 14),  # (In batches of 0 was dropped, so this line has none)
    ]


def test_the_examples_of_docs_19_plan_and_run(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    docs = (Path(__file__).resolve().parents[2] / "docs/19-large-sources.md").read_text()
    first, second = (block.split("```", 1)[0] for block in docs.split("```gherkin\n")[1:3])
    for text in (first, second):
        path = root / "features/docs.feature"
        path.write_text(text)
        assert plan_feature(path, {"video": "data/talk.mp4"}, root=root) == []


def test_a_list_source_rejects_a_batch_at_run_time(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = feature(
        root,
        '\n  Scenario: Main\n    Each x in {input.items} run "Pass"\n      In batches of 2\n'
        + PASS,
    )
    run = run_feature(path, {"items": ["a", "b"]}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    assert run.failure.message == "In batches of does not apply to an Each over a list; remove it"


MADE = """
  Scenario: Make
    Then take the number 7
      As: seven
    Return {seven.n}
"""


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("{input.source}", "an Each over a File needs 'In chunks of <size>' under it"),
        ("{made.value}", "Each needs a list, a Rows value or a File, not int"),
    ],
)
def test_a_source_known_only_at_run_time_is_checked_there(
    tmp_path: Path, source: str, message: str
) -> None:
    root = large_project(tmp_path)
    main = (
        f'\n  Scenario: Main\n    Run "Make"\n      As: made\n    Each x in {source} run "Pass"\n'
    )
    path = feature(root, main + PASS + MADE)
    run = run_feature(path, {"source": "data/talk.mp4"}, root=root)
    assert run.status == "failed", run.explain()
    assert run.failure is not None and run.failure.reason == "error"
    assert run.failure.message == message


def test_a_slice_parameter_fed_by_a_list_fails_at_run_time(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    body = '\n  Scenario: Main\n    Each x in {input.items} run "Pass"\n' + PASS.replace(
        "Then take the number 1", "Then read the slice {each.x}"
    )
    run = run_feature(feature(root, body), {"items": [1]}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and "slice parameter takes a Slice" in (
        run.failure.message or ""
    )
