"""`skein run --on <instance>`: the engine is a job (docs/16 · The engine as a job)."""

from __future__ import annotations

import io
import json
import shutil
import time
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.engine_job import EngineJob
from skein.api.results import Run
from skein.api.stores import Stores
from skein.cli import main
from skein.executors.local import LocalExecutor
from skein.model.controls import Stop
from skein.model.stores import StoreError
from skein.storage.logs import Console
from skein.testing.stores import MemoryRoot, MemoryStore
from skein.testing.switches import CONFIGURED
from tests.look.picture import screen_of
from tests.unit.look.support import Terminal, plain

pytestmark = pytest.mark.own_executor  # where a line runs is what these tests are about

URL = "memory://engine-job"
TOML = f"""[store]
url = "{URL}"
[executors]
order = ["near", "far"]
[executors.near]
type = "local"
[executors.far]
type = "remote-test"
offers = ["gpu"]
"""
STEPS = '''import os
from pathlib import Path

from skein import File, Result, then


@then("read {data:file}", outputs={"text": str, "folder": str})
def read(ctx, data: File):
    """Read a file."""
    folder = os.environ.get("SKEIN_PROJECT_ROOT", "")
    return Result(0, outputs={"text": data.path.read_text(), "folder": folder})


@then("read all {data:files}", outputs={"texts": list})
def read_all(ctx, data):
    """Read files."""
    return Result(0, outputs={"texts": [d.path.read_text() for d in data]})


@then("tell the key", env=["THE_KEY:secret", "PLAIN"], outputs={"n": int, "plain": str})
def tell(ctx):
    """How long the key is."""
    print("the key is", ctx.env["THE_KEY"])
    return Result(0, outputs={"n": len(ctx.env["THE_KEY"]), "plain": ctx.env.get("PLAIN", "")})


@then("fail")
def fail(ctx):
    """Fail."""
    return Result.fail("as asked")
'''


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryRoot:
    MemoryStore.roots.pop(URL, None)
    root = tmp_path / "project"
    for name, text in {"skein.toml": TOML, "steps/s.py": STEPS}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (root / "flows").mkdir()
    (tmp_path / "words.txt").write_text("a word")
    monkeypatch.chdir(root)
    return MemoryStore.root(URL)


READ = (
    "  THEN read {input.data}\n    AS [beside]\n"
    "  THEN read {input.data}\n    REQUIRES [gpu]\n    AS [there]\n  RETURN {beside.text}\n"
)


def flow(text: str) -> None:
    Path("flows/f.skein").write_text(f"FLOW: f\n{text}")


def start(follow: bool = True, **options: Any) -> Run:
    return Skein(".").run("flows/f.skein", on="far", follow=follow, **options)


def state(remote: MemoryRoot, run: Run) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(remote.objects[f"{run.id}/run.json"])
    return found


def test_a_run_whose_engine_is_a_job(remote: MemoryRoot, tmp_path: Path) -> None:
    flow(READ)
    run = start(inputs={"data": str(tmp_path / "words.txt")})
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    beside, there = run.outputs("beside"), run.outputs("there")
    assert beside["text"] == there["text"] == "a word"
    # Neither line saw this project; each had its own copy.
    here = str(Path.cwd())
    assert here not in (beside["folder"], there["folder"]) and beside["folder"] != there["folder"]
    found = state(remote, run)
    assert (found["status"], found["on"]) == ("passed", "far")
    job = json.loads(remote.objects[f"{run.id}/engine/1/job.json"])
    assert job["step"] == "skein.builtin.engine:run"
    assert job["options"]["project"]["snapshot"] in remote.objects
    assert len([key for key in remote.objects if key.startswith("snapshots/")]) == 1


def test_the_command_prints_the_run_and_returns(
    remote: MemoryRoot, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flow(READ)
    data = f"data={tmp_path / 'words.txt'}"
    assert main(["run", "flows/f.skein", "--on", "far", "--input", data]) == 0
    [name] = {key.split("/")[0] for key in remote.objects if key.endswith("/run.json")}
    assert f"run {name}: submitted to far" in capsys.readouterr().out
    until = time.monotonic() + 60
    while json.loads(remote.objects[f"{name}/run.json"])["status"] != "passed":
        assert time.monotonic() < until
        time.sleep(0.1)


def test_wait_follows_the_run_and_returns_its_exit_status(
    remote: MemoryRoot, capsys: pytest.CaptureFixture[str]
) -> None:
    flow("  THEN fail\n")
    assert main(["run", "flows/f.skein", "--on", "far", "--wait"]) == 1
    assert "as asked" in capsys.readouterr().out


def test_show_from_another_folder(
    remote: MemoryRoot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    flow(READ)
    run = start(inputs={"data": str(tmp_path / "words.txt")})
    other = tmp_path / "other"
    shutil.copytree(Path.cwd(), other, ignore=shutil.ignore_patterns(".runs", ".logs"))
    monkeypatch.chdir(other)
    capsys.readouterr()
    assert main(["show", str(run.id)]) == 0
    printed = capsys.readouterr().out
    assert "beside" in printed and "there" in printed and "a word" in printed
    assert main(["show", str(run.id), "there"]) == 0
    assert "steps/s.py" in capsys.readouterr().out


def test_a_submitted_run_can_be_seen(remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch) -> None:
    flow("  THEN fail\n")
    from skein.testing.remote_executor import RemoteTestExecutor

    submit = RemoteTestExecutor.submit
    seen: list[str] = []

    def look(self: RemoteTestExecutor, job: Any) -> Any:
        [listed] = Skein(".").list_runs("submitted")
        seen.append(listed["status"])
        assert "submitted" in Skein(".").show(listed["id"]).text()
        return submit(self, job)

    monkeypatch.setattr(RemoteTestExecutor, "submit", look)
    start(follow=True)
    assert seen == ["submitted"]


def test_a_pattern_of_files_and_a_list_of_files(remote: MemoryRoot, tmp_path: Path) -> None:
    for name in ("a", "b"):
        (tmp_path / f"{name}.md").write_text(name)
    flow(
        "  THEN read all ../*.md\n    AS [all]\n  RUN [Files]\n    AS [many]\n"
        "  RETURN {all.texts}\n"
        "\n  SCENARIO OUTLINE: Files\n    THEN read {file}\n      AS [one]\n"
        "    RETURN {one.text}\n    PER [file] IN {input.files}\n"
    )
    run = start(inputs={"files": [str(tmp_path / "a.md"), str(tmp_path / "words.txt")]})
    assert run.status == "passed", run.explain()
    assert run.outputs("all") == {"texts": ["a", "b"]}
    assert run.outputs("many")["results"] == ["a", "a word"]


def test_the_values_of_the_environment(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("THE_KEY", "very-secret-value")
    monkeypatch.setenv("PLAIN", "plain")
    flow("  THEN tell the key\n    AS [t]\n")
    run = start()
    assert run.status == "passed", run.explain()
    assert run.outputs("t") == {"n": 17, "plain": "plain"}
    assert not [k for k, data in remote.objects.items() if b"very-secret-value" in data]


def test_a_secret_that_no_line_needs_stays_here(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    with open("steps/s.py", "a") as stream:
        stream.write(
            '\n\n@then("not used", env=["SKEIN_SPECIAL:secret"])\ndef other(ctx):\n'
            '    """Not used."""\n    return Result(0)\n'
        )
    monkeypatch.setenv("SKEIN_SPECIAL", "very-secret-value")
    monkeypatch.setenv("SKEIN_PLAIN", "plain")
    flow("  THEN fail\n")
    run = start()
    job = json.loads(remote.objects[f"{run.id}/engine/1/job.json"])
    assert "SKEIN_PLAIN" in job["env"] and "SKEIN_SPECIAL" not in job["env"]


def test_a_secret_that_the_instance_lacks(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skein.testing.remote_executor import RemoteTestExecutor

    monkeypatch.setattr(RemoteTestExecutor, "check_secrets", lambda self, names: list(names))
    monkeypatch.setenv("THE_KEY", "here only")
    monkeypatch.setenv("PLAIN", "")
    flow("  THEN tell the key\n")
    run = start()
    assert [p.code for p in run.problems] == ["P048"] and "far" in run.problems[0].message
    assert remote.objects == {}


def test_a_run_that_stops_after_a_line(remote: MemoryRoot, tmp_path: Path) -> None:
    flow(READ)
    run = start(inputs={"data": str(tmp_path / "words.txt")}, stop=Stop.to(2))
    assert (run.status, run.exit_status) == ("paused", 3), run.explain()
    assert run.stopped is not None and run.stopped["line"] == 2


def test_a_second_engine_job_ends_at_once(remote: MemoryRoot, tmp_path: Path) -> None:
    flow(READ)
    run = start(inputs={"data": str(tmp_path / "words.txt")})
    own = ("/engine/", "/project-snapshot/")  # what the job itself leaves

    def rest() -> dict[str, bytes]:
        return {k: v for k, v in remote.objects.items() if not any(part in k for part in own)}

    before = rest()
    sk = Skein(".")
    from skein.api.engine_job import EngineJob
    from skein.api.engine_needs import Needs

    again = EngineJob(sk, "far", sk.open_run(str(run.id)), None)
    first = json.loads(remote.objects[f"{run.id}/engine/1/job.json"])
    again.submit(first["params"]["command"], Needs((), ()))
    assert again.handle is not None
    result = again.executor.wait(again.handle)
    assert result.code == 1 and "has started already" in (result.message or "")
    assert rest() == before


def problem_of(**options: Any) -> str:
    [found] = Skein(".", **options).run("flows/f.skein", on=ON[0]).problems
    assert found.code == "P051"
    return found.message


ON = ["far"]


def test_what_it_needs(remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Stores, "store_url", property(CONFIGURED))  # whatever the suite's switch
    flow("  THEN fail\n")
    assert "the run store is the folder" in problem_of(runs=tmp_path / "runs")
    ON[0] = "near"
    assert "need a shared folder" in problem_of()
    ON[0] = "nowhere"
    assert "no executor instance has this name" in problem_of()


def test_a_flow_outside_the_project(remote: MemoryRoot, tmp_path: Path) -> None:
    (tmp_path / "g.skein").write_text("FLOW: g\n  THEN fail\n")
    run = Skein(".").run(tmp_path / "g.skein", on="far")
    assert [p.code for p in run.problems] == ["P051"] and "not in the project" in str(run.problems)


def test_an_engine_that_cannot_begin(remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch) -> None:
    flow("  THEN fail\n")

    def refuse(self: LocalExecutor, job: Any) -> Any:
        raise RuntimeError("no room on the cluster")

    from skein.testing.remote_executor import RemoteTestExecutor

    monkeypatch.setattr(RemoteTestExecutor, "submit", refuse)
    run = start()
    assert (run.status, run.exit_status) == ("failed", 4)
    assert run.failure is not None and "no room on the cluster" in run.failure.message
    assert state(remote, run)["status"] == "failed"


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        (["--wait"], "alone it follows a run started with --on"),
        (["--on", "far", "--export", "out"], "needs --wait"),
    ],
)
def test_options_that_do_not_fit(
    remote: MemoryRoot, capsys: pytest.CaptureFixture[str], arguments: list[str], said: str
) -> None:
    flow("  THEN fail\n")
    assert main(["run", "flows/f.skein", *arguments]) == 2
    assert said in capsys.readouterr().err


BOOM = '''from skein import then


@then("boom")
def boom(ctx):
    """Raise."""
    raise ValueError("no such thing")
'''


@pytest.mark.parametrize("person", [True, False])
def test_a_traceback_of_the_engine_job_is_the_place_for_a_person(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, person: bool
) -> None:
    for name in ("CI", "NO_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)
    Path("steps/b.py").write_text(BOOM)
    flow("  THEN boom\n")
    stream = Terminal() if person else io.StringIO()
    start(console=Console(stream))
    text = stream.getvalue()
    if person:
        seen = [plain(line).strip() for line in screen_of(text)]
        assert "steps/b.py:7 in boom" in seen
        assert any("ValueError: no such thing" in line for line in seen)
        assert not any("Traceback" in line or "raise " in line or 'File "' in line for line in seen)
    else:
        assert "engine | boom | Traceback (most recent call last):" in text
        assert "engine | boom |     raise ValueError" in text


def test_a_long_message_of_an_exception_of_the_engine_job_is_whole(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("CI", "NO_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)
    message = " ".join(f"word{number}" for number in range(80))
    Path("steps/b.py").write_text(BOOM.replace("no such thing", message))
    flow("  THEN boom\n")
    stream = Terminal()
    start(console=Console(stream))
    seen = " ".join(plain(stream.getvalue()).split())
    assert f"boom | ValueError: {message}" in seen


FAR = '''import os

from skein import then


@then("crash")
def crash(ctx):
    """End the process without a word."""
    os._exit(9)


@then("boom far")
def boom(ctx):
    """Raise."""
    raise ValueError("no such thing")
'''


def failed_far(step: str) -> tuple[Skein, str]:
    Path("steps/far.py").write_text(FAR)
    flow(f"  THEN {step}\n    REQUIRES [gpu]\n")
    sk = Skein(".")
    run = sk.run("flows/f.skein")
    assert run.status == "failed", run.explain()
    return sk, str(run.id)


def away(*_: object) -> Any:
    raise StoreError("the store is away")


def test_show_names_no_log_of_a_step_that_crashed(remote: MemoryRoot) -> None:
    sk, run_id = failed_far("crash")
    assert not [key for key in remote.objects if key.endswith("step.log")]
    shown = sk.show(run_id)
    [execution] = shown.json()["executions"]
    found = {k: v for k, v in execution.items() if k.startswith("log")}
    assert not found, (found, sorted((sk.runs_dir() / run_id / "steps").rglob("*.log")))
    assert "log file" not in shown.text() + sk.show(run_id, "2").text()


def test_show_names_a_log_in_the_store_that_cannot_be_fetched(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sk, run_id = failed_far("boom far")
    for log in (sk.runs_dir() / run_id / "steps").rglob("step.log"):
        log.unlink()
    fetch = remote.download

    def no_logs(key: str, to: Path) -> None:
        if key.endswith("step.log"):
            away()
        fetch(key, to)

    monkeypatch.setattr(remote, "download", no_logs)
    shown = sk.show(run_id)
    [execution] = shown.json()["executions"]
    address = execution["log_in_store"]
    assert address.startswith(f"{URL}/{run_id}/steps/")
    assert address.removeprefix(f"{URL}/") in remote.objects
    assert f"log file is not here, get it from: {address}" in shown.text()
    monkeypatch.setattr(remote, "list", away)  # now it does not answer at all
    shown = sk.show(run_id)
    [execution] = shown.json()["executions"]
    assert execution["log_maybe_in_store"] == address and "log_in_store" not in execution
    assert f"the store did not answer, it may be at: {address}" in shown.text()


def no_journal(remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, times: int) -> None:
    """The store does not answer about a journal, this many times."""
    ask, left = remote.list, [times]

    def answer(prefix: str) -> list[str]:
        if "journal" in prefix and left[0]:
            left[0] -= 1
            away()
        return ask(prefix)

    monkeypatch.setattr(remote, "list", answer)


def test_a_store_that_fails_once_at_the_end_keeps_the_run_passed(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow(READ)
    end = EngineJob.ended

    def ended(job: EngineJob, result: Any) -> Run:
        no_journal(remote, monkeypatch, 1)
        return end(job, result)

    monkeypatch.setattr(EngineJob, "ended", ended)
    with pytest.raises(OSError, match="the store is away"):
        start(inputs={"data": str(tmp_path / "words.txt")})
    [key] = [key for key in remote.objects if key.endswith("/run.json")]
    assert json.loads(remote.objects[key])["status"] == "passed"


def test_resume_names_the_error_of_the_store(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow(READ)
    run = start(inputs={"data": str(tmp_path / "words.txt")})
    assert run.status == "passed", run.explain()
    no_journal(remote, monkeypatch, 1)
    resumed = Skein(".").resume(str(run.id), on="far")
    assert "the store is away" in resumed.explain()


@pytest.mark.parametrize("elsewhere", [False, True], ids=["here", "another machine"])
def test_a_run_that_draws_the_id_of_another_leaves_it_whole(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, elsewhere: bool
) -> None:
    drawn = iter(["20260101-000000-aaaa"] * 2 + ["20260101-000000-bbbb"])
    monkeypatch.setattr("skein.api.stores.new_run_id", lambda: next(drawn))
    other = tmp_path / "other"
    shutil.copytree(Path.cwd(), other)
    flow("  THEN fail\n")
    first = start()
    before = {key: data for key, data in remote.objects.items() if key.startswith(f"{first.id}/")}
    if elsewhere:  # its own `.runs`, and the same store
        monkeypatch.chdir(other)
    Path("flows/f.skein").write_text("FLOW: g\n  THEN fail\n")
    second = start()
    assert (first.id, second.id) == ("20260101-000000-aaaa", "20260101-000000-bbbb")
    assert {key: remote.objects[key] for key in before} == before
    assert state(remote, second)["status"] == "failed"
