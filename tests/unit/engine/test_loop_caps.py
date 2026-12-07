import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/judge.py").write_text(
        "from skein import Result, then\n"
        '@then("judge {text}", codes={2: "rejected"})\n'
        "def judge(ctx, text):\n"
        '    """Always reject."""\n'
        "    return Result(2)\n"
    )
    return Skein(tmp_path)


def run(project: Skein, body: str) -> Any:
    path = Path(project.root) / "loop.feature"
    path.write_text("Feature: Loop\n" + body)
    return project.run(path, {"items": ["a", "b"]}, executor="inline")


def executions(result: Any) -> list[str]:
    return [e["frame"] for e in result.executions if e["attempts"]]


def test_the_cap_counts_jumps_and_the_next_match_fails(project: Skein) -> None:
    result = run(
        project,
        "  Scenario: Main\n    Then judge it\n      On rejected go to: Main, at most 2 times\n",
    )
    assert result.status == "failed"
    assert result.failure is not None and result.failure.reason == "loop_cap"
    assert len(executions(result)) == 3
    jumps = [
        record
        for record in map(json.loads, (result.dir / "journal.jsonl").read_text().splitlines())
        if record["type"] == "jump"
    ]
    assert [list(j["counters"].values()) for j in jumps] == [[1], [2]]


def test_counters_are_per_frame(project: Skein) -> None:
    result = run(
        project,
        '  Scenario: Main\n    Each item in {input.items} run "Loop"\n'
        "      As: loops\n      Keep going\n"
        "  Scenario: Loop\n    Then judge {each.item}\n"
        "      On rejected go to: Loop, at most 1 times\n",
    )
    assert result.status == "passed", result.explain()
    assert result.outputs("loops") == {"results": [None, None], "failed": 2}
    assert executions(result) == ["root/1.1", "root/1.1", "root/1.2", "root/1.2"]
