"""Replay every prefix of the journals of finished feature runs."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from skein_sample.drivers import Chat, GitLab, Model

from skein import Skein
from skein.engine.resume import ResumeError, rebuild
from skein.engine.runtime import EngineRuntime
from skein.model.context import RunContext
from skein.model.serialize import from_json
from skein.sdk.fakes import fake
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout
from skein.storage.store import open_store
from tests.features.support import FIXTURES, copy_sample

PROJECTS = Path(__file__).parents[2] / "features/projects"
MR = {"repo": "group/app", "mr_iid": 42, "event": "merge_request_event", "project": "group/app"}
HIGH = {"label": "high", "reason": "touches payments", "tokens": 120}
FAILING = [{"value": 8, "tokens": 10}, *[{"$raise": "model unavailable"}] * 3]
CASES: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
    ("features/route-new-mr.feature", MR, {}),
    ("features/route-new-mr.feature", MR, {"classify": HIGH}),
    ("features/route-new-mr.feature", {**MR, "event": "push"}, {}),
    ("features/readiness.feature", {}, {}),
    ("features/fix-loop.feature", {}, {"judge": {"accepted": False, "reason": "no", "tokens": 1}}),
    ("features/failure-demo.feature", {}, {}),
    (str(PROJECTS / "readiness-keep-going.feature"), {}, {"score": {"$sequence": FAILING}}),
    (str(PROJECTS / "call-returns.feature"), {}, {}),
]


def drivers(answers: dict[str, Any]) -> dict[str, Any]:
    base = yaml.safe_load((FIXTURES / "model.yaml").read_text())["answers"]
    model = fake(Model, answers={**base, **answers})
    return {
        "gitlab": fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml"),
        "chat": fake(Chat, from_yaml=FIXTURES / "chat.yaml"),
        "model": model,
    }


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[tuple[Skein, Any, Any]]]:
    sample = copy_sample(tmp_path_factory.mktemp("replay"))
    project = Skein(sample, runs=sample / ".runs")
    found = []
    for path, inputs, answers in CASES:
        used = drivers(answers)
        run = project.run(sample / path, inputs, executor="inline", driver_objects=used)
        registry = project._registry_with(used)
        planned = project._plan(sample / path, inputs, registry)
        assert planned.plan is not None
        found.append((project, run, (planned.plan, registry)))
    yield found


def runtime(project: Skein, run: Any, plan: Any, registry: Any) -> EngineRuntime:
    store = open_store(f"file://{project.runs_dir()}", run.id)
    return EngineRuntime(plan, registry, RunLayout(run.id, store), {})


def is_async_watcher(rt: EngineRuntime, name: str) -> bool:
    step = rt.steps.get(name)
    return step is not None and step.keyword == "Watch" and not step.blocking


def test_every_case_finished(runs: list[tuple[Skein, Any, Any]]) -> None:
    statuses = [run.status for _, run, _ in runs]
    assert statuses == [
        "passed",
        "passed",
        "skipped",
        "passed",
        "failed",
        "failed",
        "passed",
        "passed",
    ]


def test_a_full_replay_rebuilds_the_root_context(runs: list[tuple[Skein, Any, Any]]) -> None:
    for project, run, (plan, registry) in runs:
        records = list(Journal(run.dir / "journal.jsonl").read())
        rt = runtime(project, run, plan, registry)
        rebuilt = rebuild(plan, records, rt)
        assert rebuilt.finished and rebuilt.pending is None
        saved = from_json(RunContext, json.loads((run.dir / "context/root.json").read_text()))
        assert rebuilt.state.root == saved, run.dir
        assert rebuilt.state.failed == (run.status == "failed")
        data = json.loads((run.dir / "run.json").read_text())
        assert rt.metrics == data["metrics"], run.dir


def test_every_prefix_gives_a_consistent_state(runs: list[tuple[Skein, Any, Any]]) -> None:
    for project, run, (plan, registry) in runs:
        records = list(Journal(run.dir / "journal.jsonl").read())
        version = 0
        for end in range(1, len(records) + 1):
            prefix = records[:end]
            rt = runtime(project, run, plan, registry)
            rebuilt = rebuild(plan, prefix, rt)
            state = rebuilt.state
            assert rebuilt.finished == any(r["type"] == "run.finished" for r in prefix)
            assert state.stack, (run.dir, end)
            assert state.stack[0].ctx.version >= version, (run.dir, end)
            version = state.stack[0].ctx.version
            started = [r for r in prefix if r["type"] == "attempt.started"]
            closed = {
                r["job_id"] for r in prefix if r["type"] in ("attempt.finished", "hook.finished")
            }
            open_jobs = [
                r
                for r in started
                if r["job_id"] not in closed and not is_async_watcher(rt, r["job"]["step"])
            ]
            expected = open_jobs[-1]["job_id"] if open_jobs else None
            assert (rebuilt.pending or {}).get("job_id") == expected, (run.dir, end)


def test_a_changed_plan_is_refused_without_force(runs: list[tuple[Skein, Any, Any]]) -> None:
    project, run, (plan, registry) = runs[0]
    records = list(Journal(run.dir / "journal.jsonl").read())
    records[0] = {**records[0], "plan_hash": "changed"}
    with pytest.raises(ResumeError, match="--force"):
        rebuild(plan, records, runtime(project, run, plan, registry))
    assert rebuild(plan, records, runtime(project, run, plan, registry), force=True).finished
