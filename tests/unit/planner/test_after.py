"""`IN PARALLEL` and `AFTER` at the end of a scenario (docs/20 · Parallel scenarios)."""

from pathlib import Path

import pytest

from skein import Skein
from tests.support.v021 import project, write

GOOD = """  RUN [One]
    AS [first]
  RUN [Two]
    AS [second]
  RUN [Join]
    AS [joined]
  THEN work {joined.value}

  SCENARIO: One
    THEN work one
      AS [own]
    RETURN {own.value}

    IN PARALLEL

  SCENARIO: Two
    THEN work two
      AS [other]
    RETURN {other.value}

    IN PARALLEL

  SCENARIO: Join
    THEN work {first.value} {second.value}
      AS [both]
    RETURN {both.value}

    AFTER [One] AND [Two]
"""


def problems(tmp_path: Path, body: str) -> list[tuple[str, str]]:
    """The code of each problem, and the text of the line it points at."""
    root = project(tmp_path)
    path = write(root, body)
    lines = path.read_text().splitlines()
    found = Skein(root).check(path)
    return [(p.code, lines[p.location.line - 1].strip() if p.location else "") for p in found]


def changed(*pairs: tuple[str, str]) -> str:
    body = GOOD
    for old, new in pairs:
        assert old in body
        body = body.replace(old, new, 1)
    return body


READS = "THEN work {first.value} {second.value}"
ONE_ENDS = "    RETURN {own.value}\n\n    IN PARALLEL\n"
TWO_ENDS = "    RETURN {other.value}\n\n    IN PARALLEL\n"
ONE_TWICE = ("  RUN [Two]\n", "  RUN [One]\n    AS [again]\n  RUN [Two]\n")


def test_the_feature_has_no_problem(tmp_path: Path) -> None:
    assert problems(tmp_path, GOOD) == []


def test_p040_an_output_read_without_after(tmp_path: Path) -> None:
    assert problems(tmp_path / "a", changed((" AND [Two]", ""))) == [("P040", READS)]
    for new in ("{first.value}", "{first.value?}"):
        body = changed(("work {joined.value}", f"work {new}"))
        assert problems(tmp_path / new, body) == [("P040", f"THEN work {new}")]


def test_a_line_inside_a_parallel_scenario_is_never_visible(tmp_path: Path) -> None:
    body = changed(("{first.value} ", "{one.own.value} "))
    assert [code for code, _ in problems(tmp_path, body)] == ["D001"]


def test_p041_not_parallel_or_not_run_before(tmp_path: Path) -> None:
    after = "AFTER [One] AND [Two]"
    body = changed((ONE_ENDS, "    RETURN {own.value}\n"))
    assert problems(tmp_path / "plain", body) == [("P041", after)]
    body = changed(("[One] AND", "[Onne] AND"), ("{first.value} ", ""))
    assert problems(tmp_path / "unknown", body) == [("P041", "AFTER [Onne] AND [Two]")]
    body = changed(("  RUN [Two]\n    AS [second]\n", ""), (" {second.value}", ""))
    assert problems(tmp_path / "missing", body) == [("P041", "RUN [Join]")]
    first = changed(
        ("  RUN [Join]\n    AS [joined]\n", ""), ("  RUN [One]", "  RUN [Join]\n  RUN [One]")
    )
    first = first.replace("  THEN work {joined.value}\n", "").replace(READS, "THEN work x")
    assert problems(tmp_path / "late", first) == [("P041", "RUN [Join]")] * 2


def test_p042_a_scenario_that_runs_twice(tmp_path: Path) -> None:
    body = changed(ONE_TWICE)
    assert problems(tmp_path / "name", body) == [("P042", "AFTER [One] AND [Two]")]
    body = changed(ONE_TWICE, ("AFTER [One]", "AFTER [first]"))
    assert problems(tmp_path / "as", body) == []


def test_p043_a_loop(tmp_path: Path) -> None:
    body = changed(
        (ONE_ENDS, ONE_ENDS + "    AFTER [Two]\n"), (TWO_ENDS, TWO_ENDS + "    AFTER [One]\n")
    )
    assert problems(tmp_path / "two", body) == [("P043", "AFTER [Two]")]
    body = changed((ONE_ENDS, ONE_ENDS + "    AFTER [One]\n"))
    assert problems(tmp_path / "self", body) == [("P043", "AFTER [One]")]


def test_p044_only_run_starts_such_a_scenario(tmp_path: Path) -> None:
    body = changed(("  RUN [Join]\n    AS [joined]\n  THEN work {joined.value}", "  GO to [Join]"))
    assert ("P044", "GO to [Join]") in problems(tmp_path / "go", body)
    route = "    ON a problem [failed]\n      GO to [Tidy up]\n"
    body = changed(("    AS [second]\n", "    AS [second]\n" + route))
    body += "\n  SCENARIO: Tidy up\n    THEN work late\n      AS [tidied]\n"
    assert [code for code, _ in problems(tmp_path / "route", body)] == ["P044"]
    body = "  BACKGROUND:\n    ON a problem [failed]\n      GO to [One]\n\n" + GOOD
    assert "P044" in [code for code, _ in problems(tmp_path / "handler", body)]


def test_a_scenario_can_go_back_to_its_own_start(tmp_path: Path) -> None:
    body = changed(("    RETURN {both.value}\n", "    GO to [Join] AT MOST 2 TIMES\n"))
    body = body.replace("  THEN work {joined.value}\n", "")
    assert problems(tmp_path, body) == []


def test_a_scenario_that_the_waiting_one_runs_can_read_the_outputs(tmp_path: Path) -> None:
    body = changed((f"    {READS}\n", "    RUN [Inner]\n"))
    body += "\n  SCENARIO: Inner\n    THEN work {first.value}\n      AS [x]\n    RETURN {x.value}\n"
    assert problems(tmp_path, body) == []


def test_a_run_on_some_paths_only(tmp_path: Path) -> None:
    skip = "  GIVEN a flag 1\n    ON it is [poor]\n      GO to [Late]\n"
    body = changed(("  RUN [Two]\n", skip + "  RUN [Two]\n"), (READS, "THEN work {first.value}"))
    body += "\n  SCENARIO: Late\n    THEN work late\n    GO to [Final]\n"
    body = body.replace(
        "  RUN [Join]\n    AS [joined]\n  THEN work {joined.value}\n", "  GO to [Final]\n"
    )
    body += "\n  SCENARIO: Final\n    RUN [Join]\n"
    assert problems(tmp_path / "unread", body) == []
    body = body.replace("THEN work {first.value}", READS)
    assert problems(tmp_path / "read", body) == [("D002", READS)]


@pytest.mark.parametrize(
    ("old", "new", "wanted"),
    [
        ("AND [Two]\n", "AND [Two]\n    AFTER [One]\n", ["S080"]),
        ("    IN PARALLEL\n", "    IN PARALLEL\n    IN PARALLEL\n", ["S080"]),
        ("    IN PARALLEL\n", "    IN PARALLEL {2}\n", ["S080"]),
        ("  RUN [Join]\n", "  AFTER [One]\n  RUN [Join]\n", ["S080"]),
        ("    THEN work one\n", "    IN PARALLEL\n    THEN work one\n", ["S080"]),
        ("[One] AND [Two]\n", "[One], [Two]\n", ["S070"]),
        ("AFTER [One] AND [Two]", "AFTER", ["S070"]),
        ("AFTER [One] AND [Two]", "After [One] AND [Two]", ["S069"]),
    ],
)
def test_where_the_words_stand(tmp_path: Path, old: str, new: str, wanted: list[str]) -> None:
    found = [code for code, _ in problems(tmp_path, changed((old, new)))]
    assert [code for code in found if code.startswith("S")] == wanted


def test_after_is_reserved(tmp_path: Path) -> None:
    assert [code for code, _ in problems(tmp_path, "  THEN work a\n    AS [after]\n")] == ["P011"]


def test_an_outline_can_be_a_parallel_scenario(tmp_path: Path) -> None:
    body = """  RUN [Every]
    AS [all]
  RUN [Join]

  SCENARIO OUTLINE: Every
    THEN work {x}
      AS [one]
    RETURN {one.value}

    PER [x] IN {input.items}
      IN PARALLEL {2}
    IN PARALLEL

  SCENARIO: Join
    THEN work {all.failed}

    AFTER [all]
"""
    assert problems(tmp_path, body) == []
