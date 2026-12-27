"""Before a run starts, each executor instance is asked for the secrets of its lines
(docs/16 · Secrets of an instance)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.stores import Stores
from skein.executors.local import LocalExecutor
from skein.registry import Registry
from skein.testing.stores import MemoryStore
from skein.testing.switches import CONFIGURED

TOML = """[store]
url = "memory://secrets-there"
[executors]
order = ["near", "far"]
[executors.near]
type = "local"
[executors.far]
type = "cluster"
offers = ["gpu"]
store = "sync"
project = "image"
[executors.far.secrets]
SHARED_KEY = "team/key"
[drivers.api]
use = "apis:RealApi"
"""
DRIVER = '''from skein import Driver, Settings, capability, setting


class Api(Driver):
    @capability(read_only=True)
    def ask(self) -> str:
        """Ask."""


class RealApi(Api):
    class Config(Settings):
        token: str = setting(secret=True, doc="The token.")

    def ask(self) -> str:
        return str(len(self.config.token))
'''
STEPS = '''from skein import Result, then


@then("use a key", env=["SHARED_KEY:secret"], outputs={"n": int})
def use_key(ctx):
    """Use a key."""
    return Result(0, outputs={"n": len(ctx.env["SHARED_KEY"])})


@then("rest")
def rest(ctx):
    """Rest."""
    return Result(0)


@then("ask the api", drivers={"api": ["ask"]}, outputs={"said": str})
def ask(ctx):
    """Ask."""
    return Result(0, outputs={"said": ctx.drivers.api.ask()})
'''
TOKEN = "SKEIN_DRIVERS__API__TOKEN"


class Cluster(LocalExecutor):
    """Its jobs find the secrets of the table in their environment, as pods do."""

    type_name = "cluster"
    engine_environment = False
    defined: dict[str, str] = {}
    asked: list[list[str]] = []
    down = False

    def check_secrets(self, names: Sequence[str]) -> list[str]:
        self.asked.append(list(names))
        if self.down:
            raise ConnectionError("the cluster does not answer")
        return [name for name in names if name not in self.defined]

    def base_env(self) -> dict[str, str]:
        return {**super().base_env(), **self.defined}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from skein.registry import discover

    known = discover.load_executors()
    monkeypatch.setattr(
        "skein.registry.load_executors", lambda problems=None: {**known, "cluster": Cluster}
    )
    monkeypatch.setattr(Cluster, "defined", {"SHARED_KEY": "abc", TOKEN: "abcd"})
    monkeypatch.setattr(Cluster, "asked", [])
    monkeypatch.setattr(Cluster, "down", False)
    MemoryStore.roots.pop("memory://secrets-there", None)
    for name, text in {
        "skein.toml": TOML,
        "apis.py": DRIVER,
        "steps/s.py": STEPS,
        "flows/f.skein": "FLOW: f\n  THEN use a key\n    REQUIRES [gpu]\n"
        "  THEN ask the api\n    REQUIRES [gpu]\n",
    }.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.delenv("SHARED_KEY", raising=False)
    monkeypatch.delenv(TOKEN, raising=False)
    assert isinstance(Skein(tmp_path).registry, Registry)
    return tmp_path


def codes(found: Any) -> list[str]:
    return [problem.code for problem in found.problems]


def test_a_secret_that_only_the_platform_has(root: Path) -> None:
    planned = Skein(root).plan("flows/f.skein")
    assert (planned.problems, planned.warnings) == ((), ())
    run = Skein(root).run("flows/f.skein")
    assert run.status == "passed", (run.problems, run.explain())
    assert (run.outputs("use_key"), run.outputs("ask")) == ({"n": 3}, {"said": "4"})
    assert Cluster.asked[-1] == ["SHARED_KEY", TOKEN]


def test_a_secret_that_the_platform_lacks(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHARED_KEY", "here, which is of no use there")
    monkeypatch.setattr(Cluster, "defined", {TOKEN: "abcd"})
    run = Skein(root).run("flows/f.skein")
    assert (run.status, run.exit_status, run.dir) == ("invalid", 2, None)
    [problem] = run.problems
    assert problem.code == "P048" and problem.location is not None and problem.location.line == 2
    assert problem.message == "secret SHARED_KEY is not defined where executor far runs this line"
    assert problem.hint is not None and "[executors.far.secrets]" in problem.hint
    assert codes(Skein(root).plan("flows/f.skein")) == ["P048"]


def test_a_line_beside_the_engine_still_needs_it_here(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = root / "flows/f.skein"
    flow.write_text(
        flow.read_text() + "  THEN ask the api\n    AS [near]\n  THEN use a key\n    AS [k]\n"
    )
    run = Skein(root).run("flows/f.skein")
    assert codes(run) == ["P017", "C003"]
    monkeypatch.setenv("SHARED_KEY", "abc")
    monkeypatch.setenv(TOKEN, "abcd")
    run = Skein(root).run("flows/f.skein")
    assert run.status == "passed", (run.problems, run.explain())


def test_a_platform_that_does_not_answer(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Cluster, "down", True)
    [problem] = Skein(root).run("flows/f.skein").problems
    assert problem.code == "P049"
    assert "executor far" in problem.message and "does not answer" in problem.message


def test_an_instance_without_lines_is_not_asked(root: Path) -> None:
    (root / "flows/f.skein").write_text("FLOW: f\n  THEN rest\n")
    assert codes(Skein(root).plan("flows/f.skein")) == []
    assert Cluster.asked == []


def test_a_folder_as_the_store_of_a_run_elsewhere(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Stores, "store_url", property(CONFIGURED))  # whatever the suite's switch
    run = Skein(root, runs=root / "runs").run("flows/f.skein")
    assert codes(run) == ["P050"]
    assert "executor far share no folder" in run.problems[0].message
    assert not (root / "runs").exists()


def test_the_secrets_of_the_store_are_asked_for(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = TOML.replace("[executors]\n", '[drivers.memory]\nuse = "apis:RealApi"\n[executors]\n')
    (root / "skein.toml").write_text(text)
    variable = "SKEIN_DRIVERS__MEMORY__TOKEN"
    monkeypatch.setenv(variable, "x")
    [first, second] = Skein(root).run("flows/f.skein").problems
    assert (first.code, second.code) == ("P048", "P048") and variable in first.message
