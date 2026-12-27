"""R26: the variables of the environment that a service names (docs/17 · Variables of a service)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.placing import secret_names_of
from skein.api.results import Run
from skein.cli import main
from skein.testing.services import free_port
from skein.testing.stores import MemoryStore
from tests.support.v021 import journal, project, write

SERVICE = '''
import os

from skein import Settings, setting
from skein.testing.services import EchoClient, EchoService


class Told(EchoClient):
    """An echo that says what its service found in its environment."""

    class Config(EchoClient.Config):
        found: str = setting("")

    def say(self, text: str) -> str:
        return self.config.found


class Server(EchoService):
    class Config(EchoService.Config):
        env: list[str] = setting([], variables=True, doc="What it reads: NAME, NAME:secret.")

    def binding(self, address):
        names = [entry.partition(":")[0] for entry in self.config.env]
        # A secret is only counted: the binding goes into the run store.
        found = [
            f"{name}={len(os.environ[name]) if 'TOKEN' in name else os.environ[name]}"
            if name in os.environ
            else f"{name} is not there"
            for name in names
        ]
        print("the token is", os.environ.get("HUB_TOKEN"))
        settings = {**super().binding(address)["settings"], "found": " ".join(found)}
        return {"use": "served:Told", "settings": settings}


class Leaks(Server):
    def binding(self, address):
        settings = super().binding(address)["settings"]
        return {"use": "served:Told", "settings": {**settings, "found": os.environ["HUB_TOKEN"]}}
'''
STEPS = '''
from skein import Result, then


@then("ask", drivers={"echo": ["say"]}, outputs={"answer": str}, dry_outputs={"answer": ""})
def ask(ctx):
    """Ask the service."""
    return Result(0, outputs={"answer": ctx.drivers.echo.say("")})
'''
FLOW = "  BACKGROUND:\n    SERVE the echo [echo]\n  THEN ask\n    WITH [echo]\n    AS [x]\n"
TOKEN = "swordfish-2"


def table(names: str = '["MODEL_HOST", "HUB_TOKEN:secret"]', cls: str = "Server") -> str:
    return f'[services.echo]\nuse = "served:{cls}"\nport = {free_port()}\nenv = {names}\n'


def flow(tmp_path: Path, config: str = "") -> tuple[Path, Path]:
    root = project(tmp_path, STEPS, config or table())
    (root / "served.py").write_text(SERVICE)
    return root, write(root, FLOW)


@pytest.fixture(autouse=True)
def variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_HOST", "10.0.0.7")
    monkeypatch.setenv("HUB_TOKEN", TOKEN)


def job_of(run: Run) -> dict[str, Any]:
    started = next(r for r in journal(run) if r["type"] == "service.started")
    return dict(started["job"])


def codes(run: Run) -> list[str]:
    return [problem.code for problem in run.problems]


def test_a_service_reads_the_variables_that_it_names(tmp_path: Path) -> None:
    root, path = flow(tmp_path)
    run = Skein(root).run(path)
    assert run.status == "passed", (run.problems, run.explain())
    assert run.outputs("x") == {"answer": f"MODEL_HOST=10.0.0.7 HUB_TOKEN={len(TOKEN)}"}
    job = job_of(run)
    assert job["env"] == {"MODEL_HOST": "MODEL_HOST", "HUB_TOKEN": "HUB_TOKEN"}
    assert job["secret_names"] == ["HUB_TOKEN"]
    assert run.dir is not None
    held = [p for p in run.dir.rglob("*") if p.is_file() and TOKEN.encode() in p.read_bytes()]
    assert held == []


def test_a_variable_that_it_does_not_name_stays_away(tmp_path: Path) -> None:
    root, path = flow(tmp_path, table('["MODEL_HOST"]'))
    run = Skein(root).run(path)
    assert run.status == "passed", (run.problems, run.explain())
    assert job_of(run)["env"] == {"MODEL_HOST": "MODEL_HOST"}


def test_a_service_that_gives_such_a_secret_away_fails(tmp_path: Path) -> None:
    root, path = flow(tmp_path, table(cls="Leaks"))
    run = Skein(root).run(path)
    assert run.failure is not None and run.failure.reason == "service_failed"


@pytest.mark.own_executor
def test_on_another_instance(tmp_path: Path) -> None:
    MemoryStore.roots.pop("memory://service-variables", None)
    places = (
        '[store]\nurl = "memory://service-variables"\n[executors]\norder = ["near", "far"]\n'
        '[executors.near]\ntype = "local"\n'
        '[executors.far]\ntype = "remote-test"\noffers = ["gpu"]\n'
    )
    root, path = flow(tmp_path, places + table() + 'requires = ["gpu"]\n')
    run = Skein(root).run(path)
    assert run.status == "passed", (run.problems, run.explain())
    assert "MODEL_HOST=10.0.0.7" in run.outputs("x")["answer"]
    held = [k for k, v in MemoryStore.root("memory://service-variables").objects.items()
            if TOKEN.encode() in v]  # fmt: skip
    assert held == []


@pytest.mark.own_executor
def test_an_instance_that_lacks_the_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from skein.testing.remote_executor import RemoteTestExecutor

    monkeypatch.setattr(RemoteTestExecutor, "check_secrets", lambda self, names: list(names))
    places = (
        '[store]\nurl = "memory://service-variables"\n[executors]\norder = ["near", "far"]\n'
        '[executors.near]\ntype = "local"\n'
        '[executors.far]\ntype = "remote-test"\noffers = ["gpu"]\n'
    )
    root, path = flow(tmp_path, places + table() + 'requires = ["gpu"]\n')
    run = Skein(root).run(path)
    assert codes(run) == ["P048"] and "HUB_TOKEN" in run.problems[0].message


@pytest.mark.own_executor
def test_the_engine_as_a_job_gets_them(tmp_path: Path) -> None:
    """The service runs beside that engine, so the job of the engine needs what it names."""
    MemoryStore.roots.pop("memory://service-variables", None)
    places = (
        '[store]\nurl = "memory://service-variables"\n[executors]\norder = ["near", "far"]\n'
        '[executors.near]\ntype = "local"\n[executors.far]\ntype = "remote-test"\n'
    )
    root, path = flow(tmp_path, places + table())
    run = Skein(root).run(path, on="far", follow=True)
    assert run.status == "passed", (run.problems, run.explain())
    assert run.outputs("x") == {"answer": f"MODEL_HOST=10.0.0.7 HUB_TOKEN={len(TOKEN)}"}
    objects = MemoryStore.root("memory://service-variables").objects
    job = json.loads(objects[f"{run.id}/engine/1/job.json"])
    assert "MODEL_HOST" in job["env"] and "HUB_TOKEN" in job["secret_names"]


def test_a_variable_that_is_not_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """As for a binding: it stops a run, and in a check only the secret one is a warning."""
    monkeypatch.delenv("HUB_TOKEN")
    root, path = flow(tmp_path)
    run = Skein(root).run(path)
    assert (run.exit_status, codes(run)) == (2, ["P017"])
    assert "HUB_TOKEN, which services.echo.env names" in run.problems[0].message
    location = run.problems[0].location
    assert location is not None and location.file.endswith("skein.toml")
    problems, warnings = Skein(root).check_all()
    assert problems == [] and [p.code for p in warnings] == ["P017"]
    monkeypatch.delenv("MODEL_HOST")
    assert [p.code for p in Skein(root).check_all()[0]] == ["P017"]


def test_the_yaml_file_names_them_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, path = flow(tmp_path)
    (root / "config/services").mkdir(parents=True)
    (root / "config/services/echo.yaml").write_text("env: [ELSEWHERE]\n")
    monkeypatch.delenv("ELSEWHERE", raising=False)
    (problem,) = Skein(root).run(path).problems
    assert problem.code == "P017" and problem.location is not None
    assert problem.location.file.endswith("config/services/echo.yaml")


def test_what_is_wrong_with_an_entry(tmp_path: Path) -> None:
    root, path = flow(tmp_path, table('["A-B"]'))
    (problem,) = Skein(root).run(path).problems
    assert problem.code == "C005" and "'A-B'" in problem.message
    root, path = flow(tmp_path, table() + '[env]\nHUB_TOKEN = "x"\n')
    assert codes(Skein(root).run(path)) == ["P027"]


def test_a_service_that_no_flow_serves_needs_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HUB_TOKEN")
    root, _ = flow(tmp_path)
    path = write(root, "  THEN work one\n")
    assert Skein(root).run(path).status == "passed"


def test_a_fake_in_its_place_needs_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HUB_TOKEN")
    monkeypatch.delenv("MODEL_HOST")
    root, path = flow(tmp_path)
    (root / "echo.yaml").write_text("answers:\n  say: scripted\n")
    run = Skein(root, drivers={"echo": "fake:echo.yaml"}).run(path)
    assert run.outputs("x") == {"answer": "scripted"}


def test_the_secret_ones_are_secrets_of_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = flow(tmp_path)
    assert secret_names_of(Skein(root)) == ["HUB_TOKEN"]
    monkeypatch.chdir(root)
    assert main(["config", "services.echo"]) == 0
    assert TOKEN not in capsys.readouterr().out
    monkeypatch.delenv("HUB_TOKEN")
    assert main(["config", "services.echo"]) == 2
