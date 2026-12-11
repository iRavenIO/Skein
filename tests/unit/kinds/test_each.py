"""RUN of an outline: one pass per item (T4.x, T13.8). Formerly `Each`."""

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


def outline(name: str = "Pass", per: str = "PER [item] IN {input.items}", subs: str = "") -> str:
    return (
        f"  SCENARIO OUTLINE: {name}\n    THEN echo {{item}}\n      AS [echoed]\n"
        f"    RETURN {{echoed.value}}\n\n    {per}\n{subs}"
    )


PASS = outline()


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/echo.py").write_text(STEPS)
    return Skein(tmp_path)


def run(project: Skein, body: str, items: Any) -> Any:
    path = Path(project.root) / "each.feature"
    path.write_text("FEATURE: Each\n" + body)
    return project.run(path, {"items": items}, executor="inline")


MAIN = "  SCENARIO: Main\n    RUN [Pass]\n      AS [echoes]\n"
STOP = "      STOP ON FAILURE\n"


def test_passes_run_in_order_on_isolated_branches(project: Skein) -> None:
    result = run(project, MAIN + PASS, ["a", "b", "c"])
    assert result.status == "passed", result.explain()
    assert result.outputs("echoes") == {
        "results": ["a", "b", "c"],
        "failed": 0,
        "rejected": None,
    }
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
    assert result.outputs("echoes") == {"results": [], "failed": 0, "rejected": None}


def test_a_value_that_is_not_a_list_fails_the_line(project: Skein) -> None:
    body = (
        "  SCENARIO: Main\n    THEN echo hello\n      AS [first]\n"
        "    RUN [Pass]\n      AS [echoes]\n" + outline(per="PER [item] IN {first.value}")
    )
    result = run(project, body, [])
    assert result.status == "failed"
    assert result.failure is not None and result.failure.reason == "error"


def test_a_known_path_that_is_not_a_list_file_is_s039_at_plan_time(project: Skein) -> None:
    # docs/20 · Sources: a path with another extension and no IN CHUNKS OF; 0.2.0 failed
    # the line at run time (an `Each` over a file needed `In chunks of`).
    path = Path(project.root) / "each.feature"
    path.write_text("FEATURE: Each\n" + MAIN + PASS)
    found = project.plan(path, {"items": "abc"}).problems
    assert [p.code for p in found] == ["S039"]


def test_a_failed_pass_fails_the_line_and_stops(project: Skein) -> None:
    result = run(project, MAIN + outline(subs=STOP), ["a", "bad", "c"])
    assert result.status == "failed"
    assert result.failure is not None and result.failure.reason == "failed"
    assert "pass 2" in (result.failure.message or "")
    assert len([e for e in result.executions if e["attempts"]]) == 2


def test_a_failed_pass_is_recorded_and_the_run_goes_on(project: Skein) -> None:
    result = run(project, MAIN + PASS, ["a", "bad", "c"])
    assert result.status == "passed", result.explain()
    echoes = result.outputs("echoes")
    assert echoes == {"results": ["a", None, "c"], "failed": 1, "rejected": echoes["rejected"]}
    assert echoes["rejected"]["root"] == "run"
    assert echoes["rejected"]["$file"].endswith("/files/rejected.jsonl")
    # Nothing is committed for a failed line, its metrics included.
    assert result.context.metrics == {"tokens": 2}


def test_nested_outlines_see_both_items(project: Skein) -> None:
    body = (
        "  SCENARIO: Main\n    RUN [Group]\n      AS [groups]\n"
        "  SCENARIO OUTLINE: Group\n    RUN [Leaf]\n      AS [leaves]\n"
        "    RETURN {leaves.results}\n\n    PER [group] IN {input.items}\n"
        "  SCENARIO OUTLINE: Leaf\n    THEN echo {group}-{item}\n      AS [joined]\n"
        "    RETURN {joined.value}\n\n    PER [item] IN {group}\n"
    )
    result = run(project, body, [["x", "y"], ["z"]])
    assert result.status == "passed", result.explain()
    assert result.outputs("groups")["results"] == [
        ["['x', 'y']-x", "['x', 'y']-y"],
        ["['z']-z"],
    ]
    frames = [e["frame"] for e in result.executions if e["attempts"]]
    assert frames == ["root/1.1/2.1", "root/1.1/2.2", "root/1.2/2.1"]
