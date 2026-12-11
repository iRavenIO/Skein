import pytest

from skein.language.references import (
    PLACEHOLDER_RE,
    check_references,
    find_references,
    split_literal_and_refs,
)
from skein.model.binding import Reference
from skein.model.feature import Location


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{input.repo}", Reference("input", ("repo",))),
        ("{config.owners.lead}", Reference("config", ("owners", "lead"))),
        ("{collect.diff}", Reference("ref", ("collect", "diff"))),
        ("{scores.results}", Reference("ref", ("scores", "results"))),
        ("{scores.failed}", Reference("ref", ("scores", "failed"))),
        ("{each.check}", Reference("each", ("check",))),
        ("{ticket}", Reference("ref", ("ticket",))),
        ("{ticket.issue}", Reference("ref", ("ticket", "issue"))),
        ("{run.id}", Reference("run", ("id",))),
        ("{run.failure.step}", Reference("run", ("failure", "step"))),
        ("{classify.reason?}", Reference("ref", ("classify", "reason"), optional=True)),
    ],
)
def test_every_form(text: str, expected: Reference) -> None:
    assert find_references(text) == [((0, len(text)), expected)]
    assert check_references(text) == []


def test_several_references_and_spans() -> None:
    text = "comment {classify.reason} on {input.mr_iid}"
    found = find_references(text)
    assert [span for span, _ in found] == [(8, 25), (29, 43)]
    assert [r.path[0] for _, r in found] == ["classify", "mr_iid"]


@pytest.mark.parametrize(
    ("text", "code", "column"),
    [
        ("notify {input.x", "S010", 8),
        ("a {b {input.x}", "S010", 3),
        ("empty {} here", "S011", 7),
        ("{input.my-repo}", "S012", 1),
        ("{input}", "S012", 1),
        ("{a..b}", "S012", 1),
        ("{env.TOKEN x}", "S012", 1),
    ],
)
def test_errors(text: str, code: str, column: int) -> None:
    problems = check_references(text, Location("f.feature", 7, 1))
    assert [p.code for p in problems] == [code]
    assert problems[0].location == Location("f.feature", 7, column)


def test_columns_are_offset_from_the_line() -> None:
    problems = check_references("x {}", Location("f.feature", 3, 5))
    assert problems[0].location == Location("f.feature", 3, 7)


def test_split_literal_and_refs() -> None:
    text, refs = split_literal_and_refs("MR {input.mr_iid} is {review.state?}")
    assert refs == [Reference("input", ("mr_iid",)), Reference("ref", ("review", "state"), True)]
    assert PLACEHOLDER_RE.sub("#", text) == "MR # is #"
    assert [m.group(1) for m in PLACEHOLDER_RE.finditer(text)] == ["0", "1"]


def test_split_without_references() -> None:
    assert split_literal_and_refs("plain text") == ("plain text", [])
