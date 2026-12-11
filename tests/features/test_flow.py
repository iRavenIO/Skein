import json
from pathlib import Path
from typing import Any

import pytest
from skein_sample.drivers import Chat, GitLab, Model

from skein.api import Run
from skein.testing import fake, run_feature
from tests.features.support import FIXTURES, feature


def test_row_11_same_step_twice(sample: Path) -> None:
    model = fake(Model, from_yaml=FIXTURES / "model.yaml")
    path = feature(
        sample,
        "  SCENARIO: Main\n"
        "    THEN score the check tests pass\n"
        "    THEN score the check docs exist\n"
        "      AS [second_score]\n",
    )
    run = run_feature(path, drivers={"model": model}, root=sample)
    assert run.status == "passed", run.explain()
    assert run.outputs("score") == {"value": 8}
    assert run.outputs("second_score") == {"value": 5}
    assert [name for name, _ in model.calls] == ["score", "score"]
    assert run.dir is not None
    assert (run.dir / "steps/0002-second_score/attempt-1/result.json").exists()


PROJECTS = Path(__file__).parent / "projects"
LOW = {"label": "low", "reason": "changes one amount", "tokens": 120}
HIGH = {"label": "high", "reason": "touches payments", "tokens": 120}
SCORES = [{"value": 8, "tokens": 10}, {"value": 5, "tokens": 10}, {"value": 9, "tokens": 10}]
ACCEPTED = {"accepted": True, "reason": "checks pass", "tokens": 50}
REJECTED = {"accepted": False, "reason": "another pass needed", "tokens": 50}


def model(**answers: Any) -> Any:
    return fake(Model, answers={"propose_fix": "sample patch", **answers})


def drivers(**answers: Any) -> dict[str, Any]:
    return {
        "gitlab": fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml"),
        "chat": fake(Chat, from_yaml=FIXTURES / "chat.yaml"),
        "model": model(**answers),
    }


def steps(run: Run, ref: str) -> int:
    return len([e for e in run.executions if e["attempts"] and ref in e["attempts"][0]["job_id"]])


def sample_feature(sample: Path, name: str) -> Path:
    return sample / "features" / name


def test_row_02_route_on_a_code(sample: Path) -> None:
    used = drivers(classify=HIGH)
    inputs = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event"}
    inputs["project"] = "group/app"
    run = run_feature(sample_feature(sample, "route-new-mr.feature"), inputs, used, root=sample)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Ask for approval", "Assign reviewers")
    assert run.outputs("classify")["risk"] == "high"
    assert run.outputs("ask_for_approval.wait_for_approval") == {"approved_by": "lead-reviewer"}
    assert [name for name, _ in used["chat"].calls] == ["ask_approval", "approval_state"]
    assert ("post_note", {"mr": 42, "text": "touches payments"}) in used["gitlab"].calls


def test_row_03_route_on_an_output(sample: Path) -> None:
    used = drivers(score={"$sequence": SCORES}, judge=ACCEPTED)
    run = run_feature(sample_feature(sample, "readiness.feature"), drivers=used, root=sample)
    assert run.status == "passed", run.explain()
    assert run.outputs("sum")["total"] == 22
    assert run.path[-1] == "Fix"
    assert "Fix" in run.path


def test_row_04_first_route_wins(sample: Path) -> None:
    run = run_feature(PROJECTS / "first-route.feature", drivers=drivers(classify=HIGH), root=sample)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Upper")
    with pytest.raises(KeyError):
        run.outputs("notify_lower")


def test_row_05_capped_loop_passes(sample: Path) -> None:
    used = drivers(judge={"$sequence": [REJECTED, ACCEPTED]})
    run = run_feature(sample_feature(sample, "fix-loop.feature"), drivers=used, root=sample)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Main")
    assert [name for name, _ in used["model"].calls].count("judge") == 2


def test_row_06_capped_loop_runs_out(sample: Path) -> None:
    used = drivers(judge=REJECTED)
    run = run_feature(sample_feature(sample, "fix-loop.feature"), drivers=used, root=sample)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "loop_cap"
    assert run.path == ("Main", "Main", "Main", "Main")
    assert [name for name, _ in used["model"].calls].count("judge") == 4


def test_row_07_call_returns(sample: Path) -> None:
    used = drivers()
    run = run_feature(PROJECTS / "call-returns.feature", drivers=used, root=sample)
    assert run.status == "passed", run.explain()
    assert run.path == ("Main", "Begin", "Finish")
    assert [call[1]["channel"] for call in used["chat"].calls] == ["finish", "main"]


def test_row_08_once_per_item(sample: Path) -> None:
    used = drivers(score={"$sequence": SCORES}, judge=ACCEPTED)
    run = run_feature(sample_feature(sample, "readiness.feature"), drivers=used, root=sample)
    assert run.status == "passed", run.explain()
    scores = run.outputs("scores")
    assert scores == {"results": [8, 5, 9], "failed": 0, "rejected": None}
    checks = [params["check"] for name, params in used["model"].calls if name == "score"]
    assert checks == ["tests", "documentation", "types"]


def test_row_09_a_pass_fails(sample: Path) -> None:
    # The score step is safe, so a failing pass uses up its three attempts.
    failing = [SCORES[0], *[{"$raise": "model unavailable"}] * 3, SCORES[2]]
    used = drivers(score={"$sequence": failing})
    run = run_feature(sample_feature(sample, "readiness.feature"), drivers=used, root=sample)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and "pass 2" in (run.failure.message or "")
    assert [name for name, _ in used["model"].calls].count("score") == 4


def test_row_10_keep_going(sample: Path) -> None:
    # The score step is safe, so a failing pass uses up its three attempts.
    failing = [SCORES[0], *[{"$raise": "model unavailable"}] * 3, SCORES[2]]
    used = drivers(score={"$sequence": failing})
    run = run_feature(PROJECTS / "readiness-keep-going.feature", drivers=used, root=sample)
    assert run.status == "passed", run.explain()
    scores = run.outputs("scores")
    assert scores == {"results": [8, None, 9], "failed": 1, "rejected": scores["rejected"]}
    assert scores["rejected"]["root"] == "run"
    assert scores["rejected"]["$file"].endswith("/files/rejected.jsonl")
    # The record of the failed pass is written by a job (docs/20 · The engine writes no data).
    rejected = scores["rejected"]
    assert run.dir is not None and rejected["root"] == "run"
    [record] = [json.loads(x) for x in (run.dir / rejected["$file"]).read_text().splitlines()]
    assert (record["pass"], record["item"], record["reason"]) == (2, 1, "error")
    assert "model unavailable" in record["message"]


MR = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event", "project": "group/app"}


def test_row_01_happy_path(sample: Path) -> None:
    used = drivers(classify=LOW)
    run = run_feature(sample_feature(sample, "route-new-mr.feature"), MR, used, root=sample)
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.path == ("Main", "Assign reviewers")
    assert run.outputs("classify")["risk"] == "low"
    assert ("post_note", {"mr": 42, "text": "changes one amount"}) in used["gitlab"].calls
    assert used["chat"].calls == []


def test_row_12_not_matched(sample: Path) -> None:
    used = drivers()
    inputs = {**MR, "event": "push"}
    run = run_feature(sample_feature(sample, "route-new-mr.feature"), inputs, used, root=sample)
    assert (run.status, run.exit_status) == ("skipped", 0)
    assert run.reason == "event 'push' in 'group/app'"
    assert [e["line"] for e in run.executions] == [12]
    assert used["gitlab"].calls == [] and used["model"].calls == []


def test_a_second_run_of_a_scenario_has_its_own_loop_count(sample: Path) -> None:
    used = drivers(judge={"$sequence": [REJECTED, ACCEPTED, REJECTED, ACCEPTED]})
    path = feature(
        sample,
        "  SCENARIO: Main\n    RUN [Repair]\n"
        "      AS [first]\n    RUN [Repair]\n      AS [second]\n"
        "  SCENARIO: Repair\n    THEN fix the failing checks\n"
        "    AND judge the fix with the rubric\n"
        '      """\n      Pass.\n      """\n'
        "      ON [rejected]\n        GO to [Repair] AT MOST 1 TIMES\n",
    )
    run = run_feature(path, drivers=used, root=sample)
    assert run.status == "passed", run.explain()
    assert [name for name, _ in used["model"].calls].count("judge") == 4
