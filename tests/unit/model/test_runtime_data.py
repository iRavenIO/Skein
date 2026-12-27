from datetime import timedelta
from typing import Any

import pytest

from skein.model.context import RunContext
from skein.model.definitions import CapabilityDef, DriverDef, ParamDef, RetryPolicy, StepDef
from skein.model.events import EVENTS, Event
from skein.model.feature import Background, Feature, Line, Location, Scenario, SubLines
from skein.model.job import RunInfo, StepJob
from skein.model.plan import BoundLine, Literal, Plan, Problem, Reference, Template, seal
from skein.model.result import REASONS, Failure, Outcome, Result
from skein.model.serialize import from_json, to_json

LOC = Location("f.skein", 1, 1)


def _job(**changes: object) -> StepJob:
    data: dict[str, object] = dict(
        job_id="r/1/run/1",
        run_id="r",
        execution=1,
        attempt=1,
        phase="run",
        step="pkg.mod:Step",
        step_hash="abc",
        params={"diff": {"$file": "steps/0001-c/files/d.patch", "root": "run"}},
        inputs=["steps/0001-c/files/d.patch"],
        error=None,
        drivers={"gitlab": {"use": "x:Y", "capabilities": ["diff"], "options": {}}},
        env={"GITLAB_TOKEN": "PUBLIC_GITLAB_TOKEN"},
        secret_names=["GITLAB_TOKEN"],
        workdir="steps/0001-c/attempt-1",
        timeout_s=300,
        dry_run=False,
    )
    data.update(changes)
    return StepJob(**data)  # type: ignore[arg-type]


def _plan(text: str = "collect") -> Plan:
    line = Line("Then", "Then", "task", text, None, SubLines(), (), LOC)
    feature = Feature("F", "", (), Background(), (Scenario("Main", (), (line,), LOC),), LOC)
    bound = BoundLine(
        line,
        "pkg:Collect",
        {
            "mr": Reference("input", ("mr",)),
            "n": Literal(2),
            "t": Template(("MR ", Reference("input", ("mr",)))),
        },
        "collect",
    )
    return Plan(feature, (bound,), "Main", None, ("mr",))


def test_result_code_range() -> None:
    assert Result(99).code == 99
    with pytest.raises(ValueError):
        Result(100)
    with pytest.raises(ValueError):
        Result(-1)
    with pytest.raises(TypeError):
        Result(True)


def test_reasons_are_the_fixed_set() -> None:
    assert {
        "failed",
        "error",
        "input_changed",
        "rate_limit",
        "unavailable",
        "auth",
        "not_found",
        "invalid_request",
        "refusal",
        "timeout",
        "crashed",
        "vetoed",
        "loop_cap",
        "too_many_failures",
        "all_passes_failed",
        "after_failed",
        "interrupted",
        "service_not_ready",
        "service_failed",
        "fail_line",
    } == REASONS
    with pytest.raises(ValueError):
        Failure("oops")
    with pytest.raises(ValueError):
        Result(1, reason="oops")


def test_outcome_constructors() -> None:
    assert Outcome.ok(Result()).is_ok
    failed = Outcome.failed(Failure("timeout", "slow", attempt=2))
    assert failed.is_failed and failed.failure is not None and failed.failure.attempt == 2
    assert Outcome.paused().is_paused


def test_job_rejects_unknown_phase() -> None:
    with pytest.raises(ValueError):
        _job(phase="later")


def test_event_names() -> None:
    assert len(EVENTS) == 9
    assert Event("step.before", {"line": 3}).data == {"line": 3}
    with pytest.raises(ValueError):
        Event("step.maybe")


def test_commit_returns_a_new_version_and_replaces_the_entry() -> None:
    ctx = RunContext("r", metrics={"tokens": 5})
    one = ctx.commit("classify", {"risk": "low", "reason": "x"}, {"tokens": 10})
    two = one.commit("classify", {"risk": "high"})
    assert ctx.version == 1 and ctx.outputs == {} and ctx.metrics == {"tokens": 5}
    assert one.version == 2 and one.metrics == {"tokens": 15}
    assert two.version == 3 and two.outputs == {"classify": {"risk": "high"}}
    assert one.outputs == {"classify": {"risk": "low", "reason": "x"}}


def test_branch_copies_and_adds_loop_items() -> None:
    root = RunContext("r", each={"outer": 1}).commit("a", {"x": 1})
    branch = root.branch("root/4.2", {"check": "tests"})
    assert branch.frame == "root/4.2" and branch.version == 1
    assert branch.each == {"outer": 1, "check": "tests"}
    assert branch.outputs == root.outputs and branch.outputs is not root.outputs
    later = branch.commit("b", {"y": 2})
    assert "b" not in root.outputs and root.each == {"outer": 1}
    assert later.outputs["b"] == {"y": 2}


def test_plan_hash_is_stable_and_sensitive() -> None:
    a = seal(_plan())
    assert a.hash == seal(_plan()).hash and len(a.hash) == 64
    assert seal(a).hash == a.hash
    assert seal(_plan("collect more")).hash != a.hash


@pytest.mark.parametrize(
    "obj",
    [
        Result(2, {"risk": "high"}, {"tokens": 1.5}, None, None, True),
        Failure("error", "boom", 1, 3),
        Outcome.failed(Failure("vetoed")),
        Event("run.started"),
        ParamDef("mr", "int", "the merge request"),
        RetryPolicy(3, 2.0),
        CapabilityDef("diff", read_only=True, params=("mr",), returns="m:Diff"),
        DriverDef("m:GitLab", ("GITLAB_TOKEN:secret",), (CapabilityDef("diff", True, True),)),
        StepDef(
            "m:Classify",
            "Then",
            "task",
            "classify {diff:file}",
            "Classify.",
            "classify",
            (ParamDef("diff", "file"),),
            drivers={"model": ("classify",)},
            outputs={"risk": "str"},
            codes={2: "high_risk"},
            retry=RetryPolicy(3, 2.0),
            methods=frozenset({"run", "on_failure"}),
            poll_s=30.0,
        ),
        Problem("P001", "unknown line", LOC, "did you mean ..."),
        RunContext("r", "root/4.1", 2, {"mr": 42}, {}, {"a": {"x": 1}}, {"t": 1.0}, ["Main"]),
        RunInfo("r", ".", "file://.runs"),
        _job(),
        _plan().lines[0],
        seal(_plan()),
    ],
    ids=lambda o: type(o).__name__,
)
def test_round_trip(obj: object) -> None:
    assert from_json(type(obj), to_json(obj)) == obj


def test_timedelta_inside_sublines_still_round_trips() -> None:
    sub = SubLines(timeout=timedelta(seconds=90))
    assert from_json(SubLines, to_json(sub)).timeout == timedelta(seconds=90)


def test_large_source_values_round_trip_through_the_context_and_the_job() -> None:
    rows: dict[str, Any] = {
        "$type": "Rows",
        "source": "steps/0001-index_rows/files/tickets.csv",
        "root": "run",
        "index": {"$file": "steps/0001-index_rows/files/tickets.offsets", "root": "run"},
        "count": 2500,
        "format": "csv",
        "size": 9,
        "mtime_ns": 1,
        "sha256": "x",
        "header": ["id"],
        "snapshot": True,
    }
    part = {"$type": "Slice", "rows": rows, "start": 0, "stop": 500}
    ctx = RunContext(
        "r", "root/2.1", 1, {}, {}, {"index_rows": {"rows": rows}}, {}, [], {"part": part}, None
    )
    assert from_json(RunContext, to_json(ctx)) == ctx
    job = _job(params={"part": part}, inputs=[rows["index"]["$file"], rows["source"]])
    assert from_json(StepJob, to_json(job)) == job
