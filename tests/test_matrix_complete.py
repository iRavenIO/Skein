"""Every row of the test matrix in docs/12 has a test, and every row test names a real row."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROW_TEST = re.compile(r"test_row_(\d+)_")


def matrix_rows() -> set[int]:
    text = (ROOT / "docs/12-testing.md").read_text()
    matrix = text.split("## The test matrix", 1)[1]
    return {int(found) for found in re.findall(r"^\| (\d+) \|", matrix, flags=re.MULTILINE)}


def row_tests() -> dict[int, list[str]]:
    found: dict[int, list[str]] = {}
    for folder in ("tests/features", "tests/smoke"):
        for path in sorted((ROOT / folder).rglob("test_*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.FunctionDef) and (match := ROW_TEST.match(node.name)):
                    where = f"{path.relative_to(ROOT)}::{node.name}"
                    found.setdefault(int(match.group(1)), []).append(where)
    return found


def test_the_matrix_has_rows() -> None:
    assert len(matrix_rows()) >= 59


def test_every_row_has_a_test() -> None:
    missing = sorted(matrix_rows() - set(row_tests()))
    assert missing == [], f"rows without a test: {missing}"


def test_every_row_test_names_a_row() -> None:
    unknown = {row: tests for row, tests in row_tests().items() if row not in matrix_rows()}
    assert unknown == {}, f"tests of rows that do not exist: {unknown}"
