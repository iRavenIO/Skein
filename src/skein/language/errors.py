"""SyntaxProblem with file, line and column."""

from __future__ import annotations

from dataclasses import dataclass

from skein.model.feature import Location
from skein.model.plan import Problem

INDENT_TAB = "S001"
INDENT_ODD = "S002"
DOC_UNTERMINATED = "S003"
TAG_BAD = "S004"
TABLE_BAD = "S077"
REF_UNCLOSED = "S010"
REF_EMPTY = "S011"
REF_BAD_NAME = "S012"


@dataclass(frozen=True)
class SyntaxProblem(Problem):
    """A problem found while reading the text of a feature."""

    def __post_init__(self) -> None:
        if not self.code.startswith("S"):
            raise ValueError(f"a syntax problem code starts with 'S', not {self.code!r}")


def syntax(code: str, message: str, location: Location, hint: str | None = None) -> SyntaxProblem:
    return SyntaxProblem(code, message, location, hint)
