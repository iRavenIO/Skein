import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from skein import Skein
from skein.engine.runtime import EngineRuntime
from skein.model.binding import Literal, Reference, Template
from skein.model.context import RunContext
from skein.model.job import StepJob
from skein.model.protocols import Executor
from skein.model.result import Result
from skein.storage.journal import Journal, JournalError
from skein.storage.layout import RunLayout
from skein.storage.store import DirectoryStore


@dataclass
class Frame:
    ctx: RunContext
    scenario: str = "Main"
    frame_id: str = "root"
    activation: str = "root"


class StubExecutor:
    name = "local"
    offers: set[str] = set()

    def __init__(self, result: Result, store: DirectoryStore) -> None:
        self.result, self.store = result, store
        self.jobs: list[StepJob] = []

    def prepare(self, run: Any) -> None:
        self.run = run

    def submit(self, job: StepJob) -> Any:
        assert list(Journal("journal.jsonl", self.store).read())[-1]["type"] == "attempt.started"
        self.jobs.append(job)
        return SimpleNamespace(job_id=job.job_id, locator=None)

    def wait(self, handle: Any) -> Result:
        return self.result


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text('[config]\npath = "a.txt"\n')
    (tmp_path / "steps/work.py").write_text(
        "from skein import then, File\n"
        '@then("work {value:int}", outputs={"value":int})\n'
        'def work(ctx,value):\n    """Work."""\n'
        '@then("make file", outputs={"file":File})\n'
        'def make_file(ctx):\n    """Make a file."""\n'
        '@then("read {f:file} and {g:files}")\n'
        'def read(ctx,f,g):\n    """Read files."""\n'
    )
    return Skein(tmp_path)


def runtime(project: Skein, text: str, result: Result) -> tuple[EngineRuntime, Frame, StubExecutor]:
    feature = Path(project.root) / "test.skein"
    feature.write_text("FLOW: Test\n  SCENARIO: Main\n" + text)
    planned = project.plan(feature, {"value": 42})
    assert not planned.problems
    assert planned.plan is not None
    store = DirectoryStore(Path(project.root) / "runs/run-1")
    stub = StubExecutor(result, store)
    executors = cast(Mapping[str, Executor], {"local": stub})
    rt = EngineRuntime(planned.plan, project.registry, RunLayout("run-1", store), executors)
    return rt, Frame(RunContext("run-1", inputs={"value": 42})), stub


def test_task_resolves_job_commits_and_journals(project: Skein) -> None:
    rt, frame, stub = runtime(
        project,
        "    THEN work {input.value}\n",
        Result(0, outputs={"value": 42}, metrics={"tokens": 5}),
    )
    outcome = rt.kind(rt.plan.lines[0]).execute(rt.plan.lines[0], frame, rt)
    assert outcome.is_ok and frame.ctx.version == 2
    assert frame.ctx.outputs == {"work": {"value": 42}}
    assert frame.ctx.metrics == rt.metrics == {"tokens": 5}
    submitted = stub.jobs[0]
    assert submitted.job_id == "run-1/1/run/1" and submitted.params == {"value": 42}
    assert submitted.workdir == "steps/0001-work/files"
    assert [record["type"] for record in rt.journal.read()] == [
        "line.started",
        "attempt.started",
        "attempt.finished",
        "commit",
    ]
    assert rt.store.exists("context/root.json")


def test_failed_task_commits_nothing(project: Skein) -> None:
    rt, frame, _ = runtime(project, "    THEN work 42\n", Result.fail("no"))
    outcome = rt.kind(rt.plan.lines[0]).execute(rt.plan.lines[0], frame, rt)
    assert outcome.failure is not None
    assert outcome.is_failed and outcome.failure.reason == "failed"
    assert frame.ctx.version == 1 and not frame.ctx.outputs
    assert [record["type"] for record in rt.journal.read()] == [
        "line.started",
        "attempt.started",
        "attempt.finished",
    ]


def test_resolution_and_optional_templates(project: Skein) -> None:
    rt, frame, _ = runtime(project, "    THEN work 42\n", Result(0, outputs={"value": 42}))
    frame.ctx = dataclasses.replace(
        frame.ctx,
        config={"nested": {"x": 0}},
        outputs={"producer": {"text": "THEN {input.value}"}},
        each={"item": "test"},
    )
    assert rt.resolve(Literal(5), frame) == 5
    assert rt.resolve(Reference("ref", ("producer", "text")), frame) == "THEN {input.value}"
    assert rt.resolve(Reference("each", ("item",)), frame) == "test"
    assert rt.resolve(Reference("run", ("id",)), frame) == "run-1"
    assert rt.resolve(Reference("ref", ("missing", "value"), True), frame) is None
    template = Template(
        (
            "value=",
            Reference("config", ("nested", "x")),
            ";",
            Reference("ref", ("missing", "value"), True),
        )
    )
    assert rt.resolve(template, frame) == "value=0;"
    with pytest.raises(ValueError, match="missing value"):
        rt.resolve(Reference("ref", ("missing", "value")), frame)


def test_file_dependencies_and_fractional_timeout(project: Skein) -> None:
    (Path(project.root) / "a.txt").write_text("a")
    rt, frame, _ = runtime(
        project,
        "    THEN make file\n    THEN read {make_file.file} and *.txt\n      TIMEOUT 10 ms\n",
        Result(0),
    )
    frame.ctx = frame.ctx.commit(
        "make_file", {"file": {"$file": "steps/0001-make_file/files/a.txt", "root": "run"}}
    )
    line = rt.plan.lines[1]
    rt.begin_line(line, frame)
    submitted = rt.build_job(line, frame)
    assert submitted.timeout_s == 0.01
    assert submitted.params["f"]["root"] == "run"
    assert submitted.params["g"] == [{"$file": "a.txt", "root": "project"}]
    assert submitted.inputs == ["steps/0001-make_file/files/a.txt"]


def test_declared_outcome_commits(project: Skein) -> None:
    rt, frame, stub = runtime(project, "    THEN work 42\n", Result(2, outputs={"value": 42}))
    definition = rt.definition(rt.plan.lines[0])
    rt.steps[definition.id] = dataclasses.replace(definition, codes={2: "special"})
    assert rt.kind(rt.plan.lines[0]).execute(rt.plan.lines[0], frame, rt).is_ok
    assert frame.ctx.outputs["work"] == {"value": 42}


def test_journal_failure_prevents_submission(project: Skein, monkeypatch: Any) -> None:
    rt, frame, stub = runtime(project, "    THEN work 42\n", Result(0, outputs={"value": 42}))

    def fail(*args: Any, **kwargs: Any) -> None:
        raise JournalError("disk full")

    monkeypatch.setattr(rt.journal, "append", fail)
    with pytest.raises(JournalError):
        rt.kind(rt.plan.lines[0]).execute(rt.plan.lines[0], frame, rt)
    assert not stub.jobs and not frame.ctx.outputs


def test_a_file_path_from_config_is_under_the_project_root(project: Skein) -> None:
    (Path(project.root) / "a.txt").write_text("a")
    rt, frame, _ = runtime(project, "    THEN read {config.path} and {config.path}\n", Result(0))
    frame.ctx = dataclasses.replace(frame.ctx, config={"path": "a.txt"})
    line = rt.plan.lines[0]
    rt.begin_line(line, frame)
    params = rt.build_job(line, frame).params
    assert params["f"] == {"$file": "a.txt", "root": "project"}
    assert params["g"] == [{"$file": "a.txt", "root": "project"}]
