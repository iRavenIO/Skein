"""`RETURN {a} AS [x] AND {b} AS [y]` (docs/20 · RETURN)."""

import pytest

from skein.language.parser import parse
from skein.model.binding import Reference
from skein.model.feature import Return
from tests.unit.language.conftest import KEYWORDS


def returned(text: str) -> tuple[Return | None, list[str], str]:
    source = f"FLOW: F\n  SCENARIO: Main\n    THEN work\n    {text}\n"
    feature, problems = parse(source, KEYWORDS, "f.skein")
    assert feature is not None
    control = feature.scenarios[0].lines[-1].control
    hint = " ".join(p.hint or "" for p in problems)
    return control if isinstance(control, Return) else None, [p.code for p in problems], hint


A, B = Reference("ref", ("a", "x")), Reference("ref", ("b",))


def test_one_value() -> None:
    assert returned("RETURN {a.x}") == (Return(A), [], "")


@pytest.mark.parametrize(
    "text",
    ["RETURN {a.x} AS [r] AND {b} AS [s]", "RETURN the report {a.x} as [r], and {b} as [s] too"],
)
def test_two_named_values(text: str) -> None:
    assert returned(text) == (Return(None, (("r", A), ("s", B))), [], "")


def test_one_named_value() -> None:
    assert returned("RETURN {b} AS [s]")[0] == Return(None, (("s", B),))


def test_a_name_twice() -> None:
    assert returned("RETURN {a.x} AS [r] AND {b} AS [r]")[1] == ["S079"]


@pytest.mark.parametrize(
    "text",
    [
        "RETURN {a.x} AS [r] AND {b}",
        "RETURN {a.x} AND {b} AS [r]",
        "RETURN {a.x} AND {b}",
        "RETURN [r] {a.x}",
        "RETURN {a.x} AS [two words]",
    ],
)
def test_every_value_needs_a_name(text: str) -> None:
    _, codes, hint = returned(text)
    assert codes == ["S070"]
    assert "name every value: RETURN {a} AS [x] AND {b} AS [y]" in hint
