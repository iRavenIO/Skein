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


# A row test must check something: an `assert`, or a call that runs or plans a feature
# (`run_feature`, `plan_feature`, `Skein(...)`, or the `skein` CLI through `main` or a helper).
RUNNERS = {"run_feature", "plan_feature", "Skein", "main", "skein", "skein_run", "run_cli"}


def checks_something(source: str) -> bool:
    """Whether the first function of `source` has an assert or calls a runner."""
    function = next(
        node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)
    )
    return _checks(function)


def _checks(function: ast.FunctionDef) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            callee = node.func
            name = callee.id if isinstance(callee, ast.Name) else getattr(callee, "attr", "")
            if name in RUNNERS:
                return True
    return False


def test_a_row_test_that_checks_nothing_is_caught() -> None:
    assert not checks_something("def test_row_01_x():\n    pass\n")
    assert not checks_something("def test_row_01_x():\n    x = 1\n    return x\n")
    assert checks_something("def test_row_01_x():\n    assert 1\n")
    assert checks_something("def test_row_01_x(p):\n    run_feature(p)\n")
    assert checks_something("def test_row_01_x(p):\n    Skein(p).plan(p)\n")
    assert checks_something("def test_row_01_x(p):\n    skein('run', p)\n")


def test_every_row_test_checks_something() -> None:
    empty = []
    for folder in ("tests/features", "tests/smoke"):
        for path in sorted((ROOT / folder).rglob("test_*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if (
                    isinstance(node, ast.FunctionDef)
                    and ROW_TEST.match(node.name)
                    and not _checks(node)
                ):
                    empty.append(f"{path.relative_to(ROOT)}::{node.name}")
    assert empty == [], f"row tests that assert nothing and run nothing: {empty}"


def test_the_matrix_has_rows() -> None:
    assert len(matrix_rows()) >= 59


def test_every_row_has_a_test() -> None:
    missing = sorted(matrix_rows() - set(row_tests()))
    assert missing == [], f"rows without a test: {missing}"


def test_every_row_test_names_a_row() -> None:
    unknown = {row: tests for row, tests in row_tests().items() if row not in matrix_rows()}
    assert unknown == {}, f"tests of rows that do not exist: {unknown}"
