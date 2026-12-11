"""`IN BATCHES OF <n>` and `IN CHUNKS OF <size>` under `PER` (T11.2, T13.4)."""

import pytest

from skein.language.keywords import parse_size
from skein.language.parser import parse
from skein.model.feature import Feature
from tests.unit.language.conftest import KEYWORDS


def per(
    subline: str,
    line: str = "SCENARIO OUTLINE: Other\n    THEN z {x}\n    PER [x] IN {input.items}",
) -> tuple[Feature | None, list[tuple[str, int]]]:
    text = f"FEATURE: X\n  SCENARIO: Main\n    RUN [Other]\n  {line}\n      {subline}\n"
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


def test_batches_and_chunks_are_read_under_per() -> None:
    feature, problems = per("IN BATCHES OF 500")
    assert problems == [] and feature is not None
    outline = feature.scenarios[1].per
    assert outline is not None and (outline.batch, outline.chunk) == (500, None)
    feature, problems = per("IN CHUNKS OF 64 MB")
    assert problems == [] and feature is not None
    outline = feature.scenarios[1].per
    assert outline is not None and (outline.batch, outline.chunk) == (None, 64 * 1024**2)


@pytest.mark.parametrize(
    "subline",
    ["IN BATCHES OF 0", "IN BATCHES OF -2", "IN BATCHES OF many", "IN CHUNKS OF 0 MB"],
)
def test_a_bad_size_is_s038_at_its_line(subline: str) -> None:
    _, problems = per(subline)
    assert problems == [("S038", 7)]


def test_a_bad_unit_is_s038() -> None:
    _, problems = per("IN CHUNKS OF 64 MiB")
    assert problems == [("S038", 7)]


@pytest.mark.parametrize(
    "line", ["THEN do it", "RUN [Other]", "WAIT until it is done", "GO to [Other]"]
)
@pytest.mark.parametrize("subline", ["IN BATCHES OF 5", "IN CHUNKS OF 1 KB"])
def test_only_under_per(line: str, subline: str) -> None:
    text = (
        f"FEATURE: X\n  SCENARIO: Main\n    {line}\n"
        f"      {subline}\n  SCENARIO: Other\n    THEN z\n"
    )
    _, problems = parse(text, KEYWORDS)
    assert ("S034", 4) in [(p.code, p.location.line if p.location else 0) for p in problems]


def test_given_twice_is_s031() -> None:
    text = (
        "FEATURE: X\n  SCENARIO: Main\n    RUN [Other]\n"
        "  SCENARIO OUTLINE: Other\n    THEN z {x}\n    PER [x] IN {input.items}\n"
        "      IN BATCHES OF 5\n      IN BATCHES OF 6\n"
    )
    feature, problems = parse(text, KEYWORDS)
    assert [p.code for p in problems] == ["S031"]
    assert feature is not None
    outline = feature.scenarios[1].per
    assert outline is not None and outline.batch == 5
