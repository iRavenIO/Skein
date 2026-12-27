"""`skein runs`, `show`, `export` and `config` with a run store that is not a folder: what one
computer ran, seen from another (docs/11, docs/16)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.model.stores import StoreError
from skein.testing.remote_executor import RemoteTestExecutor
from skein.testing.stores import MemoryRoot, MemoryStore

pytestmark = pytest.mark.own_executor  # where a line runs is what these tests are about

URL = "memory://views"
TOML = f"""[store]
url = "{URL}"
[executors]
order = ["near", "far"]
[executors.near]
type = "local"
[executors.far]
type = "remote-test"
offers = ["gpu"]
[executors.far.secrets]
SKEIN_DRIVERS__API__TOKEN = "vault/api"
[drivers.api]
use = "apis:HttpApi"
"""
DRIVER = '''from skein import Driver, Settings, capability, setting


class Api(Driver):
    @capability(read_only=True)
    def who(self) -> str:
        """Who asks."""


class HttpApi(Api):
    class Config(Settings):
        token: str | None = setting(None, secret=True, doc="A token, if the service wants one.")

    def who(self) -> str:
        return "nobody" if self.config.token is None else f"somebody {len(self.config.token)}"
'''
STEPS = '''from skein import File, Folder, Result, then


@then("write {text}", outputs={"file": File, "folder": Folder})
def write(ctx, text):
    """Write a file and a folder."""
    print("writing")
    (ctx.workdir / "a.txt").write_text(text)
    (ctx.workdir / "many").mkdir()
    for name in "bc":
        (ctx.workdir / "many" / name).write_text(name)
    made = {"file": File(ctx.workdir / "a.txt"), "folder": Folder.at(ctx.workdir / "many")}
    return Result(0, outputs=made)


@then("ask who", drivers={"api": ["who"]}, env=["THE_KEY:secret"], outputs={"who": str})
def ask(ctx):
    """Ask."""
    return Result(0, outputs={"who": ctx.drivers.api.who()})
'''
WRITE = (
    "FLOW: f\n  THEN write hello\n    REQUIRES [gpu]\n    AS [made]\n"
    "  RETURN {made.file} AS [text], {made.folder} AS [all]\n"
)


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryRoot:
    MemoryStore.roots.pop(URL, None)
    root = tmp_path / "project"
    files = {"skein.toml": TOML, "steps/s.py": STEPS, "flows/f.skein": WRITE, "apis.py": DRIVER}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    monkeypatch.delenv("SKEIN_DRIVERS__API__TOKEN", raising=False)
    monkeypatch.chdir(root)
    return MemoryStore.root(URL)


def go_elsewhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    other = tmp_path / "other"
    shutil.copytree(Path.cwd(), other, ignore=shutil.ignore_patterns(".runs", ".logs"))
    monkeypatch.chdir(other)
    return other


def test_the_runs_of_the_store(
    remote: MemoryRoot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = Skein(".").run("flows/f.skein")
    assert first.status == "passed", first.explain()
    go_elsewhere(tmp_path, monkeypatch)
    second = Skein(".").run("flows/f.skein")
    assert main(["runs"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(" | ")[0] for line in lines] == sorted([str(first.id), str(second.id)])
    assert all("flows/f.skein | passed" in line for line in lines)
    assert main(["runs", "--status", "failed"]) == 0
    assert capsys.readouterr().out == ""
    assert {r["id"] for r in Skein(".").runs_of("flows/f.skein")} == {first.id, second.id}


def test_the_newer_state_counts(remote: MemoryRoot) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.dir is not None
    old = {**json.loads((run.dir / "run.json").read_text()), "status": "paused", "finished": ""}
    (run.dir / "run.json").write_text(json.dumps(old))
    assert [r["status"] for r in Skein(".").list_runs()] == ["passed"]


def test_show_and_export_a_run_of_another_computer(
    remote: MemoryRoot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run = Skein(".").run("flows/f.skein")
    go_elsewhere(tmp_path, monkeypatch)
    assert main(["show"]) == 0
    assert str(run.id) in capsys.readouterr().out
    out = tmp_path / "out"
    assert main(["export", "last", str(out), "--include", "all"]) == 0
    assert (out / "text.txt").read_text() == "hello"
    assert [p.name for p in sorted((out / "all").iterdir())] == ["b", "c"]
    assert (out / "journal.jsonl").read_text().count("\n") > 4
    assert (out / "plan.json").is_file() and list((out / "logs").rglob("step.log"))


def test_show_fetches_no_file_that_a_step_made(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = Skein(".").run("flows/f.skein")
    go_elsewhere(tmp_path, monkeypatch)
    folder = Skein(".").show(str(run.id)).folder
    assert not list(folder.rglob("a.txt")) and list(folder.rglob("result.json"))


def test_the_result_of_a_run_of_another_computer_as_an_input(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Skein(".").run("flows/f.skein")
    go_elsewhere(tmp_path, monkeypatch)
    Path("flows/g.skein").write_text("FLOW: g\n  THEN write {input.text}\n    AS [w]\n")
    run = Skein(".").run("flows/g.skein", {"text": "run://last/f/text"})
    assert run.status == "passed", (run.problems, run.explain())


def test_a_store_that_does_not_answer(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Skein(".").run("flows/f.skein")

    def down(*_: object, **__: object) -> None:
        raise StoreError("no route to the store")

    monkeypatch.setattr(MemoryRoot, "list", down)
    monkeypatch.setattr(MemoryRoot, "get", down)
    for command in (["runs"], ["show", "nothing"], ["runs", "summary", "--flow", "flows/f.skein"]):
        assert main(command) == 2
        assert "no route to the store" in capsys.readouterr().err
    assert main(["show", str(run.id)]) == 0  # what is here can still be read


def test_config_says_where_each_instance_has_its_secrets_from(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("THE_KEY", "a-value-nobody-sees")
    assert main(["config"]) == 0
    printed = capsys.readouterr().out
    token = "SKEIN_DRIVERS__API__TOKEN"
    assert "executors.near.secrets.THE_KEY = *** (the engine's environment)\n" in printed
    assert f"executors.near.secrets.{token} = <missing> (the engine's environment)\n" in printed
    assert f"executors.far.secrets.{token} = *** ([executors.far.secrets])\n" in printed
    assert "a-value-nobody-sees" not in printed and "vault/api" not in printed
    assert main(["config", "--json"]) == 0
    entries = {e["address"]: e for e in json.loads(capsys.readouterr().out)["settings"]}
    assert entries[f"executors.far.secrets.{token}"]["source"] == "[executors.far.secrets]"
    assert entries[f"executors.near.secrets.{token}"]["value"] is None


@pytest.mark.parametrize(("listed", "who"), [(True, "somebody 11"), (False, "nobody")])
def test_an_optional_secret_that_only_the_instance_has(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, listed: bool, who: str
) -> None:
    """The table of the instance says that it has the secret; without it the default counts."""
    base = RemoteTestExecutor.base_env

    def with_token(self: RemoteTestExecutor) -> dict[str, str]:
        return {**base(self), "SKEIN_DRIVERS__API__TOKEN": "of-platform"}

    monkeypatch.setattr(RemoteTestExecutor, "base_env", with_token)
    monkeypatch.setattr(RemoteTestExecutor, "check_secrets", lambda self, names: [])
    monkeypatch.setenv("THE_KEY", "key")
    if not listed:
        text = TOML.replace("[executors.far.secrets]\n", "").replace(
            'SKEIN_DRIVERS__API__TOKEN = "vault/api"\n', ""
        )
        Path("skein.toml").write_text(text)
    Path("flows/w.skein").write_text(
        "FLOW: w\n  THEN ask who\n    REQUIRES [gpu]\n    AS [far]\n  THEN ask who\n    AS [near]\n"
    )
    run = Skein(".").run("flows/w.skein")
    assert run.status == "passed", (run.problems, run.explain())
    assert run.outputs("near") == {"who": "nobody"}
    assert run.outputs("far") == {"who": "nobody"}  # a line beside the engine shares the binding
    Path("flows/w.skein").write_text("FLOW: w\n  THEN ask who\n    REQUIRES [gpu]\n    AS [far]\n")
    run = Skein(".").run("flows/w.skein")
    assert run.outputs("far") == {"who": who}, run.explain()
