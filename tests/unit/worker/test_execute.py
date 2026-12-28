import dataclasses
import json
import logging
from pathlib import Path
from typing import Any, cast

import pytest

from skein import Driver, Settings, setting
from skein.model.job import StepJob
from skein.sdk.contract import step_hash
from skein.sdk.fakes import fake
from skein.sdk.loading import load_symbol
from skein.storage.store import DirectoryStore
from skein.worker.execute import _StoreLog, execute

SOURCE = '''
from skein import Driver, File, Result, Then, Wait, capability, then, watch
from skein.sdk.driver import DriverError

class Service(Driver):
    @capability(read_only=True)
    def read(self, key: str) -> int: ...
    @capability(read_only=True)
    def other(self) -> int: ...

class Implementation(Service):
    def read(self, key: str) -> int:
        return 42

@then("work {value:int}", outputs={"value": int})
def work(ctx, value):
    """Produce one number."""
    ctx.metrics.add("tokens", 5)
    ctx.log.info("value %s", value)
    return Result(0, outputs={"value": value})

@then("echo {text}", outputs={"text": str, "nested": dict})
def echo(ctx, text):
    """Return the text, and put it in a metric name."""
    ctx.metrics.add("calls-" + text, 1)
    return Result(0, outputs={"text": text, "nested": {"list": [text]}}, message=text)

@then("wrong", outputs={"value": int})
def wrong(ctx):
    """Return a wrong type."""
    return Result(0, outputs={"value": "wrong"})

@then("large", outputs={"value": str})
def large(ctx):
    """Return too much text."""
    return Result(0, outputs={"value": "x" * 2097152})

@then("read", drivers={"service": ["read"]}, outputs={"value": int})
def read(ctx):
    """Read the service."""
    return Result(0, outputs={"value": ctx.drivers.service.read("x")})

@then("undeclared", drivers={"service": ["read"]})
def undeclared(ctx):
    """Attempt an undeclared capability."""
    ctx.drivers.service.other()

@then("error")
def error(ctx):
    """Raise a retryable error."""
    raise RuntimeError("broken")

@then("none")
def none(ctx):
    """Return nothing."""

@then("code")
def code(ctx):
    """Return an undeclared code."""
    return Result(2)

@then("write file", outputs={"file": File})
def write_file(ctx):
    """Write a portable file output."""
    path = ctx.workdir / "output.txt"
    path.write_text("data")
    return Result(0, outputs={"file": File(path)})

@then("outside file {file:file}", outputs={"file": File})
def outside_file(ctx, file):
    """Return a file outside the work directory."""
    return Result(0, outputs={"file": file})

@then("read file {file:file}", outputs={"text": str})
def read_file(ctx, file):
    """Read a portable file parameter."""
    return Result(0, outputs={"text": file.read_text()})

@then("identity", outputs={"key": str, "env": dict})
def identity(ctx):
    """Expose scoped job facts for testing."""
    return Result(0, outputs={"key": ctx.idempotency_key, "env": dict(ctx.env)})

class Hooks(Then):
    """Write each phase marker."""
    pattern = "hooks"
    def run(self, ctx):
        ctx.log.info("run")
    def on_failure(self, ctx, error):
        ctx.log.info("failure: %s", error["reason"])
    def cleanup(self, ctx):
        ctx.log.info("cleanup")

class Poll(Wait):
    """Begin then poll."""
    pattern = "poll"
    def begin(self, ctx):
        (ctx.workdir / "begun").write_text("yes")
    def check(self, ctx):
        return (ctx.workdir / "ready").exists()

@watch("watch snapshot", events=["step.after"])
def watch_snapshot(ctx, event):
    """Check that the run snapshot cannot be changed."""
    assert ctx.run.inputs["value"] == 42
    try:
        ctx.run.inputs["value"] = 99
    except TypeError:
        return Result(0)
    raise RuntimeError("run snapshot was mutable")
'''


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "worker_steps.py").write_text(SOURCE)
    (tmp_path / "answers.yaml").write_text("answers:\n  read: 17\n")
    return tmp_path


def job(project: Path, step: str = "work", **changes: Any) -> StepJob:
    identifier = f"worker_steps:{step}"
    cls: Any = load_symbol(identifier, project)
    base = StepJob(
        job_id="run-1/1/run/1",
        run_id="run-1",
        execution=1,
        attempt=1,
        phase="run",
        step=identifier,
        step_hash=step_hash(cls.to_def()),
        params={"value": 42} if step == "work" else {},
        inputs=[],
        error=None,
        drivers={},
        env={},
        secret_names=[],
        workdir="steps/0001-work/files",
        timeout_s=10,
        dry_run=False,
        options={"logdir": "steps/0001-work/attempt-1"},
    )
    return dataclasses.replace(base, **changes)


def test_normal_result_metrics_and_logs(project: Path) -> None:
    store = DirectoryStore(project / "run")
    result = execute(job(project), project, store)
    assert result.code == 0 and result.outputs == {"value": 42}
    assert result.metrics == {"tokens": 5}
    assert b"value 42" in store.read_bytes("steps/0001-work/attempt-1/step.log")


@pytest.mark.parametrize(
    "step, message",
    [
        ("wrong", "output value must have type int"),
        ("large", "return a File"),
        ("code", "undeclared code"),
    ],
)
def test_invalid_outputs_are_not_retryable(project: Path, step: str, message: str) -> None:
    result = execute(job(project, step), project, DirectoryStore(project / "run"))
    assert result.message is not None
    assert result.reason == "error" and not result.retryable and message in result.message


def test_contract_mismatch_does_not_run(project: Path) -> None:
    store = DirectoryStore(project / "run")
    result = execute(job(project, step_hash="changed"), project, store)
    assert result.reason == "error" and not result.retryable
    assert result.message is not None
    assert "step contract differs" in result.message and not result.metrics


def binding(use: str = "worker_steps:Implementation") -> dict[str, Any]:
    return {
        "service": {
            "use": use,
            "capabilities": ["read"],
            "options": {},
            "contract": "worker_steps:Service",
        }
    }


def test_driver_implementation_and_fake_binding(project: Path) -> None:
    store = DirectoryStore(project / "run")
    for use, expected in (("worker_steps:Implementation", 42), ("fake:answers.yaml", 17)):
        result = execute(job(project, "read", drivers=binding(use)), project, store)
        assert result.code == 0 and result.outputs == {"value": expected}


def test_driver_objects_and_nonretryable_error(project: Path) -> None:
    service = cast(type[Driver], load_symbol("worker_steps:Service", project))
    driver = fake(service, answers={"read": 99})
    store = DirectoryStore(project / "run")
    result = execute(job(project, "read", drivers=binding()), project, store, {"service": driver})
    assert result.outputs == {"value": 99} and driver.calls == [("read", {"key": "x"})]
    assert store.list("driver-state")
    bad: Any = fake(service, answers={"read": {"$raise": "permanent", "retryable": False}})

    # Explicit DriverError keeps its flag regardless of how a fake is scripted.
    def permanent(key: str) -> int:
        from skein.sdk.driver import DriverError

        raise DriverError("permanent", retryable=False)

    bad.read = permanent
    result = execute(job(project, "read", drivers=binding()), project, store, {"service": bad})
    assert result.reason == "invalid_request" and not result.retryable


def test_undeclared_capability_and_step_exception(project: Path) -> None:
    store = DirectoryStore(project / "run")
    result = execute(job(project, "undeclared", drivers=binding()), project, store)
    assert result.message is not None
    assert result.reason == "error" and "did not declare capability other" in result.message
    result = execute(job(project, "error"), project, store)
    assert result.reason == "error" and result.retryable
    assert b"RuntimeError: broken" in store.read_bytes("steps/0001-work/attempt-1/step.log")
    assert execute(job(project, "none"), project, store).code == 0


def test_file_outputs_and_parameters_are_portable(project: Path) -> None:
    store = DirectoryStore(project / "run")
    result = execute(job(project, "write_file"), project, store)
    marker = result.outputs["file"]
    assert marker == {"$file": "steps/0001-work/files/output.txt", "root": "run"}
    result = execute(job(project, "read_file", params={"file": marker}), project, store)
    assert result.outputs == {"text": "data"}
    (project / "input.txt").write_text("project data")
    marker = {"$file": "input.txt", "root": "project"}
    result = execute(job(project, "read_file", params={"file": marker}), project, store)
    assert result.outputs == {"text": "project data"}
    result = execute(job(project, "outside_file", params={"file": marker}), project, store)
    assert result.reason == "error" and not result.retryable
    assert result.message is not None
    assert "workdir" in result.message


def test_file_escape_is_rejected(project: Path) -> None:
    marker = {"$file": "../outside.txt", "root": "project"}
    result = execute(
        job(project, "read_file", params={"file": marker}), project, DirectoryStore(project / "run")
    )
    assert result.reason == "error" and not result.retryable


def test_environment_and_identity(project: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("SKEIN_WORKER_TEST_VALUE", "value")
    result = execute(
        job(project, "identity", env={"DECLARED": "SKEIN_WORKER_TEST_VALUE"}),
        project,
        DirectoryStore(project / "run"),
    )
    assert result.outputs == {"key": "run-1:1", "env": {"DECLARED": "value"}}


def test_each_phase_and_pending_checks(project: Path) -> None:
    store = DirectoryStore(project / "run")
    for phase in ("run", "on_failure", "cleanup"):
        result = execute(
            job(project, "Hooks", phase=phase, error={"reason": "failed"}), project, store
        )
        assert result.code == 0
    log = store.read_bytes("steps/0001-work/attempt-1/step.log")
    assert b"run\n" in log and b"failure: failed\n" in log and b"cleanup\n" in log
    assert execute(job(project, "Poll", phase="begin"), project, store).code == 0
    assert execute(job(project, "Poll", phase="check"), project, store).pending
    store.write_bytes("steps/0001-work/files/ready", b"yes")
    result = execute(job(project, "Poll", phase="check"), project, store)
    assert result.code == 0 and not result.pending


def test_watcher_snapshot_is_read_only(project: Path) -> None:
    store = DirectoryStore(project / "run")
    store.write_bytes("context/root.json", json.dumps({"inputs": {"value": 42}}).encode())
    result = execute(
        job(project, "watch_snapshot", params={"event": {}}, run_view="context/root.json"),
        project,
        store,
    )
    assert result.code == 0
    result = execute(job(project, run_view="context/root.json"), project, store)
    assert result.message is not None
    assert result.reason == "error" and "only Watch" in result.message


def test_masking_callback(project: Path) -> None:
    store = DirectoryStore(project / "run")
    result = execute(job(project), project, store, mask=lambda text: text.replace("42", "0"))
    assert result.outputs == {"value": 42}  # values are masked, not the numbers of the JSON text
    assert b"value 0" in store.read_bytes("steps/0001-work/attempt-1/step.log")


SECRETS = ['pa"ss-word', "pa\\ss-word", "line1\nline2", "geheimnisß€x"]


@pytest.mark.parametrize("secret", SECRETS)
def test_secrets_are_masked_as_values_not_as_json_text(project: Path, secret: str) -> None:
    from skein.env.masking import Masker

    store = DirectoryStore(project / "run")
    result = execute(
        job(project, "echo", params={"text": "token=" + secret}),
        project,
        store,
        mask=Masker([secret]).mask,
    )
    assert result.outputs == {"text": "token=***", "nested": {"list": ["token=***"]}}
    assert result.message == "token=***"
    assert result.metrics == {"calls-token=***": 1}
    log = store.read_bytes("steps/0001-work/attempt-1/step.log").decode()
    assert "an output contained a secret value" in log


MADE, OTHERS = "made-during-the-run-4f", 'of-the-step/"x" 9k'

EXCERPTING = '''
from skein import Driver, Result, capability, then

class Answers(Driver):
    @capability(read_only=True)
    def show(self, text: str, made: str) -> list: ...

class Excerpting(Answers):
    def show(self, text: str, made: str) -> list:
        self.secret(made)
        self.shown = [self.excerpt(text, limit) for limit in range(20, 40)]
        return self.shown

@then("show {text} with {made}", drivers={"answers": ["show"]})
def show(ctx, text, made):
    """Show the answer of a service."""
    ctx.drivers.answers.show(text, made)
    return Result(0)
'''


@pytest.mark.parametrize("fast", [True, False])
def test_an_excerpt_in_a_job_knows_the_secrets_of_the_job(project: Path, fast: bool) -> None:
    from skein.env.masking import Masker, shorten

    (project / "excerpt_steps.py").write_text(EXCERPTING)
    cls: Any = load_symbol("excerpt_steps:show", project)
    driver: Any = cast(type[Driver], load_symbol("excerpt_steps:Excerpting", project))()
    masker = Masker([OTHERS])
    text = f"{'.' * 20}{json.dumps(OTHERS)[1:-1]} {MADE} and more"
    given = job(
        project,
        step="work",
        params={"text": text, "made": MADE},
        drivers={"answers": {"use": "unused", "capabilities": ["show"]}},
    )
    given = dataclasses.replace(
        given, step="excerpt_steps:show", step_hash=step_hash(cls.to_def()), env={}
    )
    result = execute(
        given,
        project,
        DirectoryStore(project / "run"),
        {"answers": driver},
        mask=masker.mask,
        hide=masker.add,
        excerpt=masker.excerpt if fast else None,
        step_class=cls,
    )
    assert result.code == 0, result.message
    full = f"{'.' * 20}*** *** and more"
    assert driver.shown == [shorten(full, limit) for limit in range(20, 40)]
    # The next job of the same object has no mask: it knows its own secrets only.
    execute(
        given,
        project,
        DirectoryStore(project / "second"),
        {"answers": driver},
        step_class=cls,
    )
    assert driver.job_excerpt is None
    assert "of-the-step" in driver.shown[-1] and MADE not in driver.shown[-1]


# Each begins inside the other's end: two passes would leave half of one of them.
JOBS, OWNS = "job-secret-AAAA-shared", "shared-BBBB-own-secret"


@pytest.mark.parametrize("given_to_the_job", ["excerpt", "mask", "no hide"])
def test_an_excerpt_masks_the_config_of_an_object_that_the_job_does_not_know(
    project: Path, given_to_the_job: str
) -> None:
    from skein.env.masking import Masker

    class Keyed(Settings):
        key: str = setting(secret=True)

    (project / "excerpt_steps.py").write_text(EXCERPTING)
    cls: Any = load_symbol("excerpt_steps:show", project)
    base: Any = load_symbol("excerpt_steps:Excerpting", project)

    class Own(base):  # type: ignore[misc]
        Config = Keyed

    driver: Any = Own()
    driver.config = Keyed(key=OWNS)
    masker = Masker([JOBS])
    joined = JOBS + OWNS.removeprefix("shared")
    text = f"{'.' * 17}{joined} {OWNS} {JOBS} and more"
    given = job(
        project,
        step="work",
        params={"text": text, "made": MADE},
        drivers={"answers": {"use": "unused", "capabilities": ["show"]}},
    )
    given = dataclasses.replace(
        given, step="excerpt_steps:show", step_hash=step_hash(cls.to_def()), env={}
    )
    result = execute(
        given,
        project,
        DirectoryStore(project / "run"),
        {"answers": driver},
        mask=masker.mask,
        hide=None if given_to_the_job == "no hide" else masker.add,
        excerpt=masker.excerpt if given_to_the_job == "excerpt" else None,
        step_class=cls,
    )
    assert result.code == 0, result.message
    for shown in driver.shown:
        assert set(shown.removesuffix("...")) <= set(".* and more")
    expected = "***" if given_to_the_job == "no hide" else f"{'.' * 17}*** *** *** and"
    assert driver.shown[-1].startswith(expected)


HALF = """
from skein import Driver, Result, capability, then

class Halves(Driver):
    @capability(read_only=True)
    def ask(self) -> str: ...

class Half(Halves):
    def ask(self) -> str:
        self.usage(model="made-up \\ud800")
        return "an answer \\ud800"

@then("ask for half", drivers={"halves": ["ask"]})
def ask(ctx):
    \"\"\"Ask a service that answers with half a surrogate pair.\"\"\"
    ctx.drivers.halves.ask()
    return Result(0)
"""


def test_half_a_surrogate_pair_in_a_call_does_not_fail_the_step(project: Path) -> None:
    (project / "half_steps.py").write_text(HALF)
    cls: Any = load_symbol("half_steps:ask", project)
    driver: Any = cast(type[Driver], load_symbol("half_steps:Half", project))()
    given = job(project, step="work", drivers={"halves": {"use": "u", "capabilities": ["ask"]}})
    given = dataclasses.replace(
        given, step="half_steps:ask", step_hash=step_hash(cls.to_def()), params={}, env={}
    )
    store = DirectoryStore(project / "run")
    result = execute(given, project, store, {"halves": driver}, step_class=cls)
    assert result.code == 0, result.message
    (path,) = (project / "run").rglob("calls.jsonl")
    assert json.loads(path.read_text(encoding="utf-8"))["extra"]["model"] == "made-up \\ud800"


def test_the_log_of_a_step_takes_half_a_surrogate_pair(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path)
    handler = _StoreLog(store, "step.log", lambda text: text)
    handler.emit(logging.makeLogRecord({"msg": "half \ud800"}))
    assert store.read_bytes("step.log") == b"half \\ud800\n"
