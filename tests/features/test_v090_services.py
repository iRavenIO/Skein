"""T20.3: the services of a run (docs/17 · Services of a run)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.results import Run
from skein.cli import main
from skein.model.controls import Stop
from skein.testing.services import free_port
from tests.support.v021 import journal, project, write

STEPS = '''
import os
import time

from skein import Result, start, then, watch


@then("ask for {text}", drivers={"echo": ["say", "who"]}, outputs={"answer": str, "pid": int},
      dry_outputs={"answer": "", "pid": 0})
def ask(ctx, text):
    """Ask the service."""
    return Result(0, outputs={"answer": ctx.drivers.echo.say(text), "pid": ctx.drivers.echo.who()})


@then("end the service", drivers={"echo": ["end"]})
def end(ctx):
    """Make the service end."""
    ctx.drivers.echo.end()
    return Result(0)


@start("when {text} answers", drivers={"echo": ["say"]}, outputs={"answer": str})
def begin(ctx, text):
    """Ask before the run starts."""
    return Result(0, outputs={"answer": ctx.drivers.echo.say(text)})


@then("rest {seconds:float}", outputs={"value": str})
def rest(ctx, seconds):
    """Sleep."""
    time.sleep(seconds)
    return Result(0, outputs={"value": "rested"})


@then("hold until {path}")
def hold(ctx, path):
    """Wait for a file."""
    while not os.path.exists(path):
        time.sleep(0.05)
    return Result(0)
'''
SERVED = "  BACKGROUND:\n    SERVE the echo [echo]\n"  # lines 2 and 3
ASK = "  THEN ask for {word}\n    WITH [echo]\n    AS [{key}]\n"
END = "  THEN end the service\n    WITH [echo]\n    ONCE\n"


def ask(word: str, key: str = "asked") -> str:
    return ASK.replace("{word}", word).replace("{key}", key)


def table(more: str = "") -> str:
    return (
        '[services.echo]\nuse = "skein.testing.services:EchoService"\n'
        f"port = {free_port()}\n{more}\n"
    )


def flow(tmp_path: Path, body: str, config: str = "") -> tuple[Path, Path]:
    root = project(tmp_path, STEPS, config or table())
    return root, write(root, SERVED + body)


def states(run: Run) -> dict[str, Any]:
    assert run.dir is not None
    found: dict[str, Any] = json.loads((run.dir / "services/echo/service.json").read_text())
    return found


def outputs(run: Run) -> list[dict[str, Any]]:
    return [e["outputs"] for e in run.executions]


def kinds(run: Run) -> list[str]:
    found = [r["type"] for r in journal(run) if r["type"].startswith("service.")]
    return [k for i, k in enumerate(found) if k != "service.started" or k not in found[i - 1 : i]]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int) -> bool:
    until = time.monotonic() + 10
    while alive(pid) and time.monotonic() < until:
        time.sleep(0.05)
    return not alive(pid)


def test_the_span_of_a_call_to_a_service_names_the_contract(tmp_path: Path) -> None:
    """R23: that of the service, and `driver` is the class that talks to it."""
    root, path = flow(tmp_path, ask("one"), table('[tracing]\nuse = "file"\n'))
    run = Skein(root).run(path)
    assert run.status == "passed" and run.dir is not None, run.explain()
    spans = [json.loads(line) for line in (run.dir / "spans.jsonl").read_text().splitlines()]
    calls = [span["attributes"] for span in spans if span["kind"] == "call"]
    assert {call["skein.contract"] for call in calls} == {"skein.testing.services:Echo"}
    assert {call["skein.driver"] for call in calls} == {"skein.testing.services:EchoClient"}


def test_a_line_talks_to_the_service_of_its_run(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one") + ask("{asked.answer}", "again"))
    run = Skein(root).run(path)
    assert run.status == "passed", run.explain()
    first, second = outputs(run)
    assert (first["answer"], second["answer"]) == ("one", "one")
    assert first["pid"] == second["pid"] != os.getpid()  # one process, beside the engine
    assert gone(first["pid"])
    state = states(run)
    assert (state["state"], state["restarts"]) == ("stopped", 0)
    assert state["address"].startswith("127.0.0.1:")
    assert kinds(run) == ["service.started", "service.ended"]
    assert journal(run)[-1]["type"] == "run.finished"


def test_a_line_waits_for_a_slow_service(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one"), table("slow_s = 1.5"))
    run = Skein(root).run(path)
    assert run.status == "passed", run.explain()
    records = journal(run)
    line = next(r for r in records if r["type"] == "line.started")
    job = next(r for r in records if r["type"] == "attempt.started")
    assert job["ts"] > line["ts"]


def test_other_lines_do_not_wait(tmp_path: Path) -> None:
    body = (
        "  RUN [Free]\n  RUN [Asks]\n  THEN work main\n"
        "\n  SCENARIO: Free\n    THEN work free\n      AS [freed]\n\n    IN PARALLEL\n"
        "\n  SCENARIO: Asks\n    THEN ask for one\n      WITH [echo]\n      AS [asked]\n"
        "\n    IN PARALLEL\n"
    )
    root, path = flow(tmp_path, body, table("slow_s = 1.5"))
    run = Skein(root).run(path)
    assert run.status == "passed", run.explain()
    ready = next(r for r in journal(run) if r["type"] == "attempt.finished" and _pid(r))
    others = [r for r in journal(run) if r["type"] == "attempt.finished" and not _pid(r)]
    assert len(others) == 2 and all(r["seq"] < ready["seq"] for r in others)


def _pid(record: dict[str, Any]) -> bool:
    return "pid" in (record["result"].get("outputs") or {})


def test_a_service_that_is_never_ready(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one"), table('never_ready = true\nready_timeout = "1 s"'))
    run = Skein(root).run(path)
    assert run.status == "failed" and run.failure is not None
    assert run.failure.reason == "service_not_ready"
    assert "the service echo was not ready after 1 s" in run.failure.message
    assert states(run)["state"] == "stopped"


def test_a_service_that_cannot_start_fails_the_line_that_needs_it(tmp_path: Path) -> None:
    root, path = flow(tmp_path, "  THEN work first\n" + ask("one"), table("fail = true"))
    run = Skein(root).run(path)
    assert run.status == "failed" and run.failure is not None
    assert run.failure.reason == "service_failed"
    assert len(run.executions) == 2  # the first line passed
    assert (states(run)["state"], states(run)["restarts"]) == ("failed", 1)
    assert kinds(run) == ["service.started", "service.ended"] * 2


def test_a_service_that_dies_is_started_once_more(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one") + END + "  THEN rest 2\n" + ask("two", "again"))
    run = Skein(root).run(path)
    assert run.status == "passed", run.explain()
    assert outputs(run)[0]["pid"] != outputs(run)[-1]["pid"]
    assert (states(run)["state"], states(run)["restarts"]) == ("stopped", 1)


def test_the_second_death_fails_the_lines_that_need_it(tmp_path: Path) -> None:
    rest = "  THEN rest 2\n    AS [{}]\n"
    body = END + rest.format("r1") + ask("one") + END + "    AS [e2]\n" + rest.format("r2")
    root, path = flow(tmp_path, body + ask("two", "final"))
    run = Skein(root).run(path)
    assert run.status == "failed" and run.failure is not None, run.explain()
    assert (run.failure.reason, run.failure.step) == ("service_failed", "final")
    assert (states(run)["state"], states(run)["restarts"]) == ("failed", 1)


def test_a_pause_ends_the_service_and_a_resume_starts_it_again(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one") + ask("two", "again"))
    paused = Skein(root).run(path, stop=Stop.to(4))
    assert paused.status == "paused", paused.explain()
    assert gone(outputs(paused)[0]["pid"])
    assert states(paused)["state"] == "stopped"
    assert journal(paused)[-1]["type"] == "run.paused"
    run = Skein(root).resume(paused.id or "")
    assert run.status == "passed", run.explain()
    first, second = outputs(run)
    assert first["pid"] != second["pid"]
    assert states(run) == {**states(run), "state": "stopped", "restarts": 0}


def test_a_dry_run_starts_no_service(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one") + "  THEN work two\n")
    run = Skein(root).run(path, dry_run=True)
    assert run.status == "passed", run.explain()
    assert kinds(run) == []
    assert run.dir is not None and not (run.dir / "services").exists()
    results = [e["attempts"][-1]["result"] if e["attempts"] else None for e in run.executions]
    assert len(results) == 2


def test_a_start_line_uses_a_service(tmp_path: Path) -> None:
    root = project(tmp_path, STEPS, table())
    path = write(
        root, SERVED + "  START when one answers\n    WITH [echo]\n    AS [first]\n" + ask("two")
    )
    run = Skein(root).run(path)
    assert run.status == "passed", run.explain()


def test_the_steps_of_the_inline_executor_use_a_service(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one"))
    run = Skein(root).run(path, executor="inline")
    assert run.status == "passed", run.explain()
    assert outputs(run)[0]["pid"] != os.getpid() and gone(outputs(run)[0]["pid"])


@pytest.mark.own_executor
def test_a_service_on_another_instance_than_its_line(tmp_path: Path) -> None:
    places = (
        '[store]\nurl = "memory://services"\n[executors]\norder = ["near", "far"]\n'
        '[executors.near]\ntype = "local"\n'
        '[executors.far]\ntype = "remote-test"\noffers = ["gpu"]\n'
    )
    root, path = flow(tmp_path, ask("one"), places + table('requires = ["gpu"]'))
    run = Skein(root).run(path)
    assert run.status == "passed", run.explain()
    started = next(r for r in journal(run) if r["type"] == "service.started")
    assert started["executor"] == "far"
    assert states(run)["state"] == "stopped"


def test_a_run_that_fails_ends_its_service(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one") + "  THEN work bad\n")
    run = Skein(root).run(path)
    assert run.status == "failed"
    assert gone(outputs(run)[0]["pid"]) and states(run)["state"] == "stopped"


def test_a_resume_goes_on_with_the_service_of_an_engine_that_was_killed(tmp_path: Path) -> None:
    marker = tmp_path / "go"
    body = ask("one") + f"  THEN hold until {marker}\n" + ask("two", "again")
    root, path = flow(tmp_path, body)
    command = [str(Path(sys.executable).parent / "skein"), "run", str(path)]
    engine = subprocess.Popen(command, cwd=root, stdout=subprocess.DEVNULL)
    folder, records = root, list[dict[str, Any]]()
    held: list[str] = []
    until = time.monotonic() + 60
    while time.monotonic() < until and not held:
        time.sleep(0.1)
        for file in (root / ".runs").glob("*/journal.jsonl"):
            folder = file.parent
            records = [json.loads(x) for x in file.read_text().splitlines(True) if x[-1] == "\n"]
            jobs = [r for r in records if r["type"] == "attempt.started" and r.get("locator")]
            held = [r["locator"] for r in jobs if r["job"]["step"].endswith(":hold")]
    os.kill(engine.pid, signal.SIGKILL)
    engine.wait()
    first = next(r["outputs"]["pid"] for r in records if r["type"] == "commit")
    assert held and alive(first)  # nothing ends the service until the run goes on
    marker.touch()
    run = Skein(root).resume(folder.name)
    assert run.status == "passed", run.explain()
    assert outputs(run)[-1]["pid"] == first and gone(first)
    assert states(run)["restarts"] == 0


def test_show_lists_the_services(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one"))
    run = Skein(root).run(path)
    address = states(run)["address"]
    assert f"service echo: stopped · {address}" in Skein(root).show(run.id or "").text()


def test_a_rerun_has_services_of_its_own(tmp_path: Path) -> None:
    root, path = flow(tmp_path, ask("one") + ask("two", "again"))
    old = Skein(root).run(path)
    new = Skein(root).rerun(old.id or "", "7")
    assert new.status == "passed", new.explain()
    assert outputs(new)[1]["pid"] != outputs(old)[1]["pid"]
    assert [r["restarts"] for r in journal(new) if r["type"] == "service.started"][0] == 0


def test_a_secret_never_reaches_the_folder_of_the_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = """
from skein.sdk.settings import setting
from skein.testing.services import EchoService


class Leaks(EchoService):
    class Config(EchoService.Config):
        key: str = setting(secret=True)

    def binding(self, address):
        return {"use": "x:Y", "settings": {"key": self.config.key}}
"""
    monkeypatch.setenv("SKEIN_SERVICES__ECHO__KEY", "swordfish-1")
    config = table().replace("skein.testing.services:EchoService", "leaky:Leaks")
    root, path = flow(tmp_path, ask("one"), config)
    (root / "leaky.py").write_text(service)
    run = Skein(root).run(path)
    assert run.failure is not None and run.failure.reason == "service_failed"
    assert run.dir is not None
    for file in run.dir.rglob("*"):
        assert not file.is_file() or b"swordfish-1" not in file.read_bytes(), file


def test_a_fake_in_place_of_a_service_whose_contract_follows_from_its_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R25: from the command line. The service does not start."""
    service = """
from skein.sdk.settings import setting
from skein.testing.services import EchoService


class Any(EchoService):
    class Config(EchoService.Config):
        api: str = setting("none")

    @property
    def contract(self):
        return {"echo": "skein.testing.services:Echo"}[self.config.api]
"""
    config = table('api = "echo"').replace("skein.testing.services:EchoService", "anything:Any")
    root, path = flow(tmp_path, ask("one"), config)
    (root / "anything.py").write_text(service)
    (root / "echo.yaml").write_text("answers:\n  say: scripted\n  who: 7\n")
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--driver", "echo=fake:echo.yaml"]) == 0
    run = Skein(root, drivers={"echo": "fake:echo.yaml"}).run(path)
    assert outputs(run) == [{"answer": "scripted", "pid": 7}]
    assert kinds(run) == []


@pytest.mark.own_executor  # another machine does not share the cache
def test_the_cache_knows_the_settings_of_a_service(tmp_path: Path) -> None:
    cached = STEPS.replace('@then("ask for {text}",', '@then("ask for {text}", cache=True,')
    config = table("slow_s = 0.1")
    root = project(tmp_path, cached, config)
    path = write(root, SERVED + ask("one"))

    def pid() -> int:
        run = Skein(root).run(path, cache=True)
        assert run.status == "passed", run.explain()
        return int(outputs(run)[0]["pid"])

    first = pid()
    assert pid() == first  # the result of the first run
    (root / "skein.toml").write_text(config.replace("0.1", "0.2"))
    assert pid() != first
