import io
import time
from pathlib import Path
from typing import Any

from skein_sample.drivers import Chat, GitLab, Model

from skein import Skein
from skein.storage.journal import Journal
from skein.storage.logs import Console
from skein.testing import fake, run_feature
from tests.features.support import FIXTURES, feature


def test_row_24_wait_block_mode(sample: Path) -> None:
    stream = io.StringIO()
    project = Skein(sample, runs=sample / ".runs")
    started = time.monotonic()
    run = project.run(
        sample / "features/wait-demo.feature", executor="inline", console=Console(stream)
    )
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert time.monotonic() - started >= 2
    output = stream.getvalue()
    assert "wait_duration: waiting for 2 s, next check in 1 s" in output
    assert " s left" in output


def test_row_25_wait_times_out(sample: Path) -> None:
    missing = sample / "never.txt"
    path = feature(sample, "  SCENARIO: Main\n    WAIT until {input.f} exists\n      TIMEOUT 3 s\n")
    started = time.monotonic()
    run = run_feature(path, {"f": str(missing)}, root=sample)
    elapsed = time.monotonic() - started
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "timeout"
    # It waited for the deadline (an immediate timeout would fail this) and kept checking.
    assert elapsed >= 3.0
    assert run.dir is not None
    records = list(Journal(run.dir / "journal.jsonl").read())
    checked = [i for i, r in enumerate(records) if r["type"] == "wait.checked"]
    finished = next(
        i for i, r in enumerate(records) if r["type"] == "jump" or r["type"] == "run.finished"
    )
    assert len(checked) >= 4 and checked[-1] < finished
    assert [records[i]["state"]["checks"] for i in checked][-1] >= 3


def route_drivers(approval: str) -> dict[str, Any]:
    return {
        "gitlab": fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml"),
        "chat": fake(Chat, answers={"ask_approval": "request-1", "approval_state": approval}),
        "model": fake(
            Model,
            answers={"classify": {"label": "high", "reason": "touches payments", "tokens": 120}},
        ),
    }


def test_row_29_resume_with_a_changed_feature(sample: Path) -> None:
    project = Skein(sample, runs=sample / ".runs", wait="exit")
    inputs = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event"}
    inputs["project"] = "group/app"
    feature_path = sample / "features/route-new-mr.feature"
    run = project.run(
        feature_path, inputs, executor="inline", driver_objects=route_drivers("pending")
    )
    assert run.status == "paused", run.explain()
    text = feature_path.read_text()
    feature_path.write_text(text.replace("TIMEOUT 2 h", "TIMEOUT 3 h"))

    assert run.id is not None
    refused = project.resume(run.id, executor="inline", driver_objects=route_drivers("approved"))
    assert (refused.status, refused.exit_status) == ("invalid", 2)
    assert "--force" in refused.problems[0].message

    forced = project.resume(
        run.id, executor="inline", driver_objects=route_drivers("approved"), force=True
    )
    assert (forced.status, forced.exit_status) == ("passed", 0), forced.explain()
    assert forced.path == ("Main", "Ask for approval", "Assign reviewers")


def test_row_26_wait_exit_mode(sample: Path) -> None:
    project = Skein(sample, runs=sample / ".runs", wait="exit")
    inputs = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event"}
    inputs["project"] = "group/app"
    pending = route_drivers("pending")
    feature_path = sample / "features/route-new-mr.feature"
    run = project.run(feature_path, inputs, executor="inline", driver_objects=pending)
    assert (run.status, run.exit_status) == ("paused", 3), run.explain()
    assert [name for name, _ in pending["chat"].calls] == ["ask_approval", "approval_state"]

    approved = route_drivers("approved")
    assert run.id is not None
    done = project.resume(run.id, executor="inline", driver_objects=approved)
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert done.path == ("Main", "Ask for approval", "Assign reviewers")
    assert done.outputs("ask_for_approval.wait_for_approval") == {"approved_by": "lead-reviewer"}
    # Begin does not run again on resume: the approval was asked for once.
    assert [name for name, _ in approved["chat"].calls] == ["approval_state"]
    assert ("post_note", {"mr": 42, "text": "touches payments"}) in approved["gitlab"].calls
