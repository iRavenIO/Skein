"""`In batches of <n>` and `In chunks of <size>` under `Each` (T11.2)."""

import pytest

from skein.language.keywords import parse_size
from skein.language.parser import parse
from skein.model.feature import Feature
from tests.unit.language.conftest import KEYWORDS


def each(
    subline: str, line: str = 'Each x in {input.items} run "Other"'
) -> tuple[Feature | None, list[tuple[str, int]]]:
    text = (
        f"Feature: X\n  Scenario: Main\n    {line}\n      {subline}\n"
        "  Scenario: Other\n    Then z\n"
    )
    feature, problems = parse(text, KEYWORDS)
    return feature, [(p.code, p.location.line if p.location else 0) for p in problems]


@pytest.mark.parametrize(
    ("text", "size"),
    [
        ("1 B", 1),
        ("512 KB", 512 * 1024),
        ("64 MB", 64 * 1024**2),
        ("64MB", 64 * 1024**2),
        ("1 GB", 1024**3),
        ("0 MB", 0),
    ],
)
def test_sizes_are_powers_of_1024(text: str, size: int) -> None:
    assert parse_size(text) == size


@pytest.mark.parametrize("text", ["64", "64 MiB", "1.5 GB", "-1 MB", "MB", "64 mb", ""])
def test_not_a_size(text: str) -> None:
    assert parse_size(text) is None


def test_batches_and_chunks_are_read_under_each() -> None:
    feature, problems = each("In batches of 500")
    assert problems == [] and feature is not None
    sublines = feature.scenarios[0].lines[0].sublines
    assert (sublines.batch, sublines.chunk) == (500, None)
    feature, problems = each("In chunks of 64 MB")
    assert problems == [] and feature is not None
    sublines = feature.scenarios[0].lines[0].sublines
    assert (sublines.batch, sublines.chunk) == (None, 64 * 1024**2)


@pytest.mark.parametrize(
    "subline", ["In batches of 0", "In batches of -2", "In batches of many", "In chunks of 0 MB"]
)
def test_a_bad_size_is_s038_at_its_line(subline: str) -> None:
    _, problems = each(subline)
    assert problems == [("S038", 4)]


def test_a_bad_unit_is_s038() -> None:
    _, problems = each("In chunks of 64 MiB")
    assert problems == [("S038", 4)]


@pytest.mark.parametrize(
    "line", ["Then do it", 'Run "Other"', "Wait until it is done", "Go to: Other"]
)
@pytest.mark.parametrize("subline", ["In batches of 5", "In chunks of 1 KB"])
def test_only_under_each(line: str, subline: str) -> None:
    _, problems = each(subline, line)
    assert ("S034", 4) in problems


def test_given_twice_is_s031() -> None:
    text = (
        'Feature: X\n  Scenario: Main\n    Each x in {input.items} run "Other"\n'
        "      In batches of 5\n      In batches of 6\n  Scenario: Other\n    Then z\n"
    )
    feature, problems = parse(text, KEYWORDS)
    assert [p.code for p in problems] == ["S031"]
    assert feature is not None and feature.scenarios[0].lines[0].sublines.batch == 5
