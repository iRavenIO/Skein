from pathlib import Path
from typing import Any

import pytest

from skein import Skein

STEPS = (
    "from skein import Result, then\n"
    '@then("echo {text}", outputs={"value": str})\n'
    "def echo(ctx, text):\n"
    '    """Echo."""\n'
    '    ctx.metrics.add("tokens", 1)\n'
    '    if text.startswith("bad"):\n'
    '        return Result.fail("bad item")\n'
    '    return Result(0, outputs={"value": text})\n'
)

PASS = "  Scenario: Pass\n    Then echo {each.item}\n      As: echoed\n    Return {echoed.value}\n"


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/echo.py").write_text(STEPS)
    return Skein(tmp_path)


def run(project: Skein, body: str, items: Any) -> Any:
    path = Path(project.root) / "each.feature"
    path.write_text("Feature: Each\n" + body)
    return project.run(path, {"items": items}, executor="inline")


MAIN = '  Scenario: Main\n    Each item in {input.items} run "Pass"\n      As: echoes\n'


def test_passes_run_in_order_on_isolated_branches(project: Skein) -> None:
    result = run(project, MAIN + PASS, ["a", "b", "c"])
    assert result.status == "passed", result.explain()
    assert result.outputs("echoes") == {"results": ["a", "b", "c"], "failed": 0}
    with pytest.raises(KeyError):
        result.outputs("echoed")
    frames = [e["frame"] for e in result.executions if e["attempts"]]
    assert frames == ["root/1.1", "root/1.2", "root/1.3"]
    assert result.context.metrics == {"tokens": 3}
    assert result.path == ("Main", "Pass", "Pass", "Pass")
    for number, item in enumerate("abc", 1):
        snapshot = (result.dir / f"context/root.1.{number}.json").read_text()
        assert f'"item": "{item}"' in snapshot


def test_an_empty_list(project: Skein) -> None:
    result = run(project, MAIN + PASS, [])
    assert result.status == "passed"
    assert result.outputs("echoes") == {"results": [], "failed": 0}


def test_a_value_that_is_not_a_list_fails_the_line(project: Skein) -> None:
    result = run(project, MAIN + PASS, "abc")
    assert result.status == "failed"
    assert result.failure is not None and result.failure.reason == "error"


def test_a_failed_pass_fails_the_line_and_stops(project: Skein) -> None:
    result = run(project, MAIN + PASS, ["a", "bad", "c"])
    assert result.status == "failed"
    assert result.failure is not None and result.failure.reason == "failed"
    assert "pass 2" in (result.failure.message or "")
    assert len([e for e in result.executions if e["attempts"]]) == 2


def test_keep_going_runs_every_pass(project: Skein) -> None:
    result = run(project, MAIN + "      Keep going\n" + PASS, ["a", "bad", "c"])
    assert result.status == "passed", result.explain()
    assert result.outputs("echoes") == {"results": ["a", None, "c"], "failed": 1}
    # Nothing is committed for a failed line, its metrics included.
    assert result.context.metrics == {"tokens": 2}


def test_nested_each_sees_both_items(project: Skein) -> None:
    body = (
        '  Scenario: Main\n    Each group in {input.items} run "Group"\n      As: groups\n'
        '  Scenario: Group\n    Each item in {each.group} run "Leaf"\n      As: leaves\n'
        "    Return {leaves.results}\n"
        "  Scenario: Leaf\n    Then echo {each.group}-{each.item}\n      As: joined\n"
        "    Return {joined.value}\n"
    )
    result = run(project, body, [["x", "y"], ["z"]])
    assert result.status == "passed", result.explain()
    assert result.outputs("groups")["results"] == [
        ["['x', 'y']-x", "['x', 'y']-y"],
        ["['z']-z"],
    ]
    frames = [e["frame"] for e in result.executions if e["attempts"]]
    assert frames == ["root/1.1/2.1", "root/1.1/2.2", "root/1.2/2.1"]
