import json
import shutil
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


@pytest.fixture
def scripted(tmp_path: Path) -> Skein:
    """A judge that answers from a script: rejected, accepted, rejected, accepted."""
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "answers.txt").write_text("2\n0\n2\n0\n")
    (tmp_path / "steps/scripted.py").write_text(
        "from pathlib import Path\n"
        "from skein import Result, then\n"
        f"ANSWERS = Path({str(tmp_path / 'answers.txt')!r})\n"
        '@then("fix it")\n'
        "def fix(ctx):\n"
        '    """Fix."""\n'
        '@then("judge it", codes={2: "rejected"})\n'
        "def judge(ctx):\n"
        '    """Answer from the script."""\n'
        "    lines = ANSWERS.read_text().splitlines()\n"
        '    ANSWERS.write_text("\\n".join(lines[1:]) + "\\n")\n'
        "    return Result(int(lines[0]))\n"
        '@then("explode", codes={2: "rejected"})\n'
        "def explode(ctx):\n"
        '    """Always rejected."""\n'
        "    return Result(2)\n"
    )
    return Skein(tmp_path)


TWICE = """  Scenario: Main
    Run "Repair"
      As: first
    Run "Repair"
      As: second
  Scenario: Repair
    Then fix it
    And judge it
      On rejected go to: Repair, at most 1 times
"""


def commits_of(result: Any) -> list[dict[str, Any]]:
    records = map(json.loads, (result.dir / "journal.jsonl").read_text().splitlines())
    return [record for record in records if record["type"] == "commit"]


def test_a_second_run_of_a_scenario_starts_its_count_again(scripted: Skein) -> None:
    result = run(scripted, TWICE)
    assert result.status == "passed", result.explain()


def test_a_resumed_run_in_the_second_call_keeps_the_right_count(scripted: Skein) -> None:
    result = run(scripted, TWICE)
    assert result.status == "passed", result.explain()
    records = [json.loads(line) for line in (result.dir / "journal.jsonl").read_text().splitlines()]
    # Cut the run just after the second call's first jump: the count is 1 in that activation.
    calls = [i for i, r in enumerate(records) if r["type"] == "call"]
    jumps = [i for i, r in enumerate(records) if r["type"] == "jump"]
    keep = next(i for i in jumps if i > calls[1]) + 1
    (result.dir / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records[:keep]))
    for record in records[keep:]:  # jobs that started later never ran
        if record["type"] == "attempt.started":
            shutil.rmtree(result.dir / record["job"]["options"]["logdir"], ignore_errors=True)
    # Rejected again: the count of this activation (1) was kept, so the route is used up.
    (Path(scripted.root) / "answers.txt").write_text("2\n0\n")
    resumed = scripted.resume(result.id, executor="inline")
    assert resumed.status == "failed"
    assert resumed.failure is not None and resumed.failure.reason == "loop_cap"


def test_every_call_gets_its_own_activation_in_the_journal(scripted: Skein) -> None:
    result = run(scripted, TWICE)
    records = [json.loads(line) for line in (result.dir / "journal.jsonl").read_text().splitlines()]
    activations = [r["activation"] for r in records if r["type"] == "call"]
    assert len(activations) == 2 and len(set(activations)) == 2


def test_a_used_up_route_commits_nothing_of_its_line(scripted: Skein) -> None:
    (Path(scripted.root) / "answers.txt").write_text("2\n2\n2\n")
    result = run(
        scripted,
        "  Scenario: Main\n    Then judge it\n      As: j\n"
        "      On rejected go to: Main, at most 1 times\n",
    )
    assert result.status == "failed"
    assert result.failure is not None and result.failure.reason == "loop_cap"
    # The first pass jumped; the second matched the used-up route: no commit for it.
    assert [c["reference"] for c in commits_of(result)] == ["j"]
