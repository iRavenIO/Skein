from pathlib import Path
from typing import Any

import pytest
import yaml
from skein_sample.drivers import Chat, GitLab, Model

from skein.api import Run
from skein.kinds.task import TaskKind
from skein.sdk.driver import DriverError
from skein.storage.journal import Journal
from skein.testing import fake, run_feature
from tests.features.support import FIXTURES, feature, local_steps

STEPS = '''from skein import Result, Then, then


@then("count wrongly", outputs={"n": int})
def count_wrongly(ctx):
    """Return text where a number is declared."""
    return Result(0, outputs={"n": "seven"})


@then("return a large text", outputs={"text": str})
def large_text(ctx):
    """Return 2 MiB of text."""
    return Result(0, outputs={"text": "x" * (2 * 1024 * 1024)})


@then("refuse on purpose")
def refuse(ctx):
    """Return a failure on purpose."""
    return Result.fail("refused")


class Tidy(Then):
    """Work, then clean up badly."""

    pattern = "work and tidy up"

    def run(self, ctx):
        return None

    def cleanup(self, ctx):
        raise RuntimeError("cleanup broke")'''


def attempts(run: Run) -> list[dict[str, Any]]:
    return [attempt for execution in run.executions for attempt in execution["attempts"]]


def test_row_23_bad_output(sample: Path) -> None:
    local_steps(sample, STEPS)
    run = run_feature(feature(sample, "  Scenario: Main\n    Then count wrongly\n"), root=sample)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "n" in (run.failure.message or "")
    assert len(attempts(run)) == 1
    assert attempts(run)[0]["result"]["retryable"] is False


def test_row_52_oversized_output(sample: Path) -> None:
    local_steps(sample, STEPS)
    run = run_feature(
        feature(sample, "  Scenario: Main\n    Then return a large text\n"), root=sample
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "File" in (run.failure.message or "")
    assert len(attempts(run)) == 1
    assert attempts(run)[0]["result"]["retryable"] is False
    assert not run.context or "large_text" not in run.context.outputs


HANDLER = "  Background:\n    On fail go to: Report the failure\n"
REPORT = (
    "  Scenario: Report the failure\n"
    "    Then notify the channel {config.team.channel} about {run.failure.step}\n"
)


def drivers(**answers: dict[str, Any]) -> dict[str, Any]:
    return {
        "gitlab": fake(GitLab, answers={**_answers("gitlab"), **answers.get("gitlab", {})}),
        "chat": fake(Chat, answers={**_answers("chat"), **answers.get("chat", {})}),
        "model": fake(Model, answers={**_answers("model"), **answers.get("model", {})}),
    }


def _answers(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((FIXTURES / f"{name}.yaml").read_text())["answers"]
    return loaded


def calls(driver: Any, name: str) -> list[dict[str, Any]]:
    return [params for called, params in driver.calls if called == name]


def test_row_13_retry_on_error(sample: Path) -> None:
    used = drivers(model={"score": {"$sequence": [{"$raise": "busy"}, {"value": 8, "tokens": 1}]}})
    run = run_feature(
        feature(sample, "  Scenario: Main\n    Then score the check tests\n"),
        drivers=used,
        root=sample,
    )
    assert run.status == "passed", run.explain()
    assert [a["attempt"] for a in attempts(run)] == [1, 2]
    assert len(calls(used["model"], "score")) == 2
    assert run.outputs("score") == {"value": 8}


def test_row_14_no_retry_when_not_safe(sample: Path) -> None:
    used = drivers(gitlab={"post_note": {"$sequence": [{"$raise": "gitlab down"}, "note-42"]}})
    run = run_feature(
        feature(sample, HANDLER + "  Scenario: Main\n    Then comment hello on 42\n" + REPORT),
        drivers=used,
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert len(calls(used["gitlab"], "post_note")) == 1
    assert len(attempts(run)) == 2  # the comment once, then the handler's notify
    assert (run.dir / "steps/0001-comment/on_failure/job.json").exists()
    assert (run.dir / "steps/0001-comment/cleanup/job.json").exists()
    assert "Report the failure" in run.path
    assert calls(used["chat"], "post") == [{"channel": "#platform-alerts", "text": "comment"}]


def test_row_15_no_retry_on_result_fail(sample: Path) -> None:
    local_steps(sample, STEPS)
    run = run_feature(
        feature(sample, "  Scenario: Main\n    Then refuse on purpose\n"), root=sample
    )
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "failed"
    assert len(attempts(run)) == 1


def test_row_18_local_handler(sample: Path) -> None:
    used = drivers(gitlab={"post_note": {"$raise": "gitlab down"}})
    run = run_feature(
        feature(
            sample,
            "  Scenario: Main\n    Then comment hello on 42\n      On fail go to: Recover\n"
            "  Scenario: Recover\n    Then notify the channel ops about {run.failure.message}\n",
        ),
        drivers=used,
        root=sample,
    )
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.path == ("Main", "Recover")
    assert calls(used["chat"], "post") == [{"channel": "ops", "text": "gitlab down"}]


def test_row_19_global_handler(sample: Path) -> None:
    used = drivers(gitlab={"post_note": {"$raise": "gitlab down"}})
    run = run_feature(
        feature(
            sample,
            HANDLER
            + "  Scenario: Main\n    Then comment hello on 42\n"
            + "    Then notify the channel never about this\n"
            + "      As: never\n"
            + REPORT,
        ),
        drivers=used,
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.path == ("Main", "Report the failure")
    assert run.failure is not None and run.failure.step == "comment"
    assert calls(used["chat"], "post") == [{"channel": "#platform-alerts", "text": "comment"}]


def test_row_20_handler_fails(sample: Path) -> None:
    used = drivers(
        gitlab={"post_note": {"$raise": "gitlab down"}}, chat={"post": {"$raise": "chat down"}}
    )
    run = run_feature(
        feature(sample, HANDLER + "  Scenario: Main\n    Then comment hello on 42\n" + REPORT),
        drivers=used,
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.path == ("Main", "Report the failure")
    assert len(calls(used["chat"], "post")) == 1
    assert run.failure is not None and run.failure.message == "gitlab down"


def test_row_22_hook_fails(sample: Path) -> None:
    local_steps(sample, STEPS)
    run = run_feature(feature(sample, "  Scenario: Main\n    Then work and tidy up\n"), root=sample)
    assert run.status == "passed", run.explain()
    hooks = run.executions[0]["hooks"]
    assert [(h["phase"], h["result"]["code"]) for h in hooks] == [("cleanup", 1)]
    assert (
        "cleanup hook of line 3 failed: error: cleanup broke" in (run.dir / "skein.log").read_text()
    )


def test_row_51_error_that_is_not_retryable(sample: Path) -> None:
    used = drivers()
    gitlab = used["gitlab"]

    class MissingDiff(type(gitlab)):  # type: ignore[misc]
        def diff(self, mr: int) -> str:
            self.calls.append(("diff", {"mr": mr}))
            raise DriverError("merge request not found", retryable=False)

    used["gitlab"] = MissingDiff()
    used["gitlab"].calls = []
    run = run_feature(
        feature(
            sample,
            HANDLER + "  Scenario: Main\n    Then collect the changed files of 42\n" + REPORT,
        ),
        drivers=used,
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert len(calls(used["gitlab"], "diff")) == 1
    assert attempts(run)[0]["result"]["retryable"] is False
    assert run.path == ("Main", "Report the failure")


def test_row_57_a_kind_raises(sample: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    original = TaskKind.execute

    def execute(self: TaskKind, line: Any, frame: Any, rt: Any) -> Any:
        if line.ref_name == "comment":
            raise RuntimeError("kind broke")
        return original(self, line, frame, rt)

    monkeypatch.setattr(TaskKind, "execute", execute)
    used = drivers()
    run = run_feature(
        feature(sample, HANDLER + "  Scenario: Main\n    Then comment hello on 42\n" + REPORT),
        drivers=used,
        root=sample,
    )
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "error"
    assert "kind broke" in (run.failure.message or "")
    assert run.path == ("Main", "Report the failure")
    assert not calls(used["gitlab"], "post_note")
    assert len(calls(used["chat"], "post")) == 1


MR = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event", "project": "group/app"}
ROUTE = "route-new-mr.feature"


def route_drivers() -> dict[str, Any]:
    return {
        "gitlab": fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml"),
        "chat": fake(Chat, from_yaml=FIXTURES / "chat.yaml"),
        "model": fake(Model, from_yaml=FIXTURES / "model.yaml"),
    }


def test_row_21_gate_says_no(sample: Path) -> None:
    config = sample / "skein.toml"
    config.write_text(config.read_text().replace("budget.tokens = 200000", "budget.tokens = 100"))
    used = route_drivers()
    run = run_feature(sample / "features" / ROUTE, MR, used, root=sample)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "vetoed"
    assert run.failure.step == "assign"
    assert "token budget of 100 is used up" in run.failure.message
    # Classify spent 120 tokens; assign never ran, so it has no execution and no hooks.
    names = [name for name, _ in used["gitlab"].calls]
    assert "assign_reviewers" not in names and "post_note" not in names
    lines = [e["line"] for e in run.executions]
    assert 25 not in lines
    assert all(not e["hooks"] for e in run.executions)


WATCHERS = '''from skein import Result, Retry, watch


@watch("every step", events=["step.after"])
def watch_steps(ctx, event):
    """Fail on every event."""
    raise RuntimeError(f"cannot log {event['step']}")


@watch(
    "the budget before each step",
    events=["step.before"],
    blocking=True,
    retry=Retry(3, "0.1s"),
)
def watch_budget(ctx, event):
    """Fail every time."""
    raise RuntimeError("budget service down")
'''


def test_row_53_async_watcher_fails(sample: Path) -> None:
    local_steps(sample, WATCHERS.split("\n\n\n@watch(\n")[0] + "\n")
    run = run_feature(sample / "features" / ROUTE, MR, route_drivers(), root=sample)
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    log = (run.dir / "skein.log").read_text()
    assert "async watcher watch_steps on step.after failed: error: cannot log collect" in log


def test_row_54_gate_fails(sample: Path) -> None:
    local_steps(sample, WATCHERS)
    used = route_drivers()
    run = run_feature(sample / "features" / ROUTE, MR, used, root=sample)
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "vetoed"
    assert run.failure.step == "collect"
    assert "budget service down" in run.failure.message
    assert used["gitlab"].calls == []
    gate_attempts = [
        r
        for r in Journal(run.dir / "journal.jsonl").read()
        if r["type"] == "attempt.started" and r["job"]["step"].endswith(":watch_budget")
    ]
    # Three attempts for collect, three for the handler's notify line, which is vetoed too.
    assert len(gate_attempts) == 6
    assert run.path == ("Main", "Report the failure")
