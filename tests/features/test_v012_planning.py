"""Stage 11, T11.2: the sub-lines of Each and the types of its source, planned and at run time."""

from pathlib import Path

import pytest

from skein.testing import plan_feature, run_feature
from tests.features.support import feature
from tests.support.rows import large_project

PASS = "    THEN take the number 1\n      AS [one]\n"


def codes(root: Path, body: str, inputs: dict[str, object] | None = None) -> list[tuple[str, int]]:
    problems = plan_feature(feature(root, body), inputs or {}, root=root)
    return sorted((p.code, p.location.line if p.location else 0) for p in problems)


def outline(name: str, per: str, subs: str = "", body: str = PASS) -> str:
    return f"\n  SCENARIO OUTLINE: {name}\n{body}\n    {per}\n{subs}"


def test_every_problem_with_its_location(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    body = (
        """
  SCENARIO: Main
    THEN index 3 test rows
    THEN take the number 1
      IN BATCHES OF 5
    RUN [A]
      AS [a]
    RUN [B]
      AS [b]
    RUN [C]
      AS [c]
    RUN [D]
      AS [d]
    RUN [E]
      AS [e]
    RUN [F]
      AS [f]
"""
        + outline("A", "PER [x] IN {index_test_rows.rows}", body=PASS.replace("one", "one_a"))
        + outline(
            "B",
            "PER [x] IN {index_test_rows.rows}",
            "      IN CHUNKS OF 1 MB\n",
            PASS.replace("one", "one_b"),
        )
        + outline("C", "PER [x] IN {take_the_number.n}", body=PASS.replace("one", "one_c"))
        + outline(
            "D",
            "PER [x] IN {index_test_rows.rows}",
            "      IN BATCHES OF 0\n",
            PASS.replace("one", "one_d"),
        )
        + outline(
            "E",
            "PER [x] IN {index_test_rows.rows}",
            "      IN BATCHES OF 2\n",
            "    THEN read the chunk {x}\n      AS [chunk_e]\n",
        )
        + outline("F", "PER [x] IN {input.video}", body=PASS.replace("one", "one_f"))
    )
    assert codes(root, body, {"video": "data/talk.mp4"}) == [
        ("D004", 11),  # an int is not a source
        ("D004", 47),  # {x} passes slices (or ints), not chunks
        ("S034", 6),  # IN BATCHES OF under a THEN line
        ("S038", 30),  # chunks over rows
        ("S038", 44),  # a batch of 0
        ("S039", 57),  # a given path that is no list file, and no IN CHUNKS OF
    ]


def test_the_examples_of_docs_19_plan_and_run(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    docs = (Path(__file__).resolve().parents[2] / "docs/19-large-sources.md").read_text()
    first, second = (block.split("```", 1)[0] for block in docs.split("```gherkin\n")[1:3])
    for text in (first, second):
        path = root / "features/docs.feature"
        path.write_text(text)
        assert plan_feature(path, {"video": "data/talk.mp4"}, root=root) == []


MADE = """
  SCENARIO: Make
    THEN take the number 7
      AS [seven]
    RETURN {RETURNED}
"""


def made(returned: str, per: str, subs: str = "", body: str = PASS) -> str:
    """Main runs Make, then an outline over what Make returned: the source is not known when
    the feature is planned."""
    main = (
        "\n  SCENARIO: Main\n    RUN [Make]\n      AS [made]\n    RUN [Pass]\n      AS [passes]\n"
    )
    return main + MADE.replace("RETURNED", returned) + outline("Pass", per, subs, body)


def test_a_list_source_with_a_batch_is_s038_when_the_value_is_given(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    body = "\n  SCENARIO: Main\n    RUN [Pass]\n      AS [passes]\n" + outline(
        "Pass", "PER [x] IN {input.items}", "      IN BATCHES OF 2\n"
    )
    assert codes(root, body, {"items": ["a", "b"]}) == [("S038", 11)]


def test_a_list_source_rejects_a_batch_at_run_time(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = feature(root, made("input.items", "PER [x] IN {made.value}", "      IN BATCHES OF 2\n"))
    run = run_feature(path, {"items": ["a", "b"]}, root=root)
    assert run.status == "failed", run.explain()
    assert run.failure is not None and run.failure.reason == "error"
    assert run.failure.message == "IN BATCHES OF does not apply to a PER over a list; remove it"


@pytest.mark.parametrize(
    ("returned", "message"),
    [
        (
            "input.source",
            "data/talk.mp4 is not a list file (.csv, .tsv, .jsonl, .json, .yaml, .yml, .txt); "
            "a PER over other files needs IN CHUNKS OF <size>",
        ),
        ("seven.n", "PER needs a list, a Rows value or a file, not int"),
    ],
)
def test_a_source_known_only_at_run_time_is_checked_there(
    tmp_path: Path, returned: str, message: str
) -> None:
    root = large_project(tmp_path)
    path = feature(root, made(returned, "PER [x] IN {made.value}"))
    run = run_feature(path, {"source": "data/talk.mp4"}, root=root)
    assert run.status == "failed", run.explain()
    assert run.failure is not None and run.failure.reason == "error"
    assert run.failure.message == message


def test_a_slice_parameter_fed_by_a_list_fails_at_run_time(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    body = made(
        "input.items",
        "PER [x] IN {made.value}",
        "      STOP ON FAILURE\n",
        "    THEN read the slice {x}\n      AS [sl]\n",
    )
    run = run_feature(feature(root, body), {"items": [1]}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and "slice parameter takes a Slice" in (
        run.failure.message or ""
    )
