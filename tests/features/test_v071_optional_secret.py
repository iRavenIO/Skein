"""A secret setting that may be absent (docs/17 · Declaring them)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

DRIVER = '''from skein import Driver, Settings, capability, setting


class Api(Driver):
    @capability(read_only=True)
    def who(self) -> str:
        """Who asks."""


class HttpApi(Api):
    class Config(Settings):
        url: str = setting("https://x", doc="Where.")
        token: str | None = setting(None, secret=True, doc="A token, if the service wants one.")

    def who(self) -> str:
        token = self.config.token
        return "nobody" if token is None else f"{len(token)} {token}"
'''
STEPS = '''from skein import Result, then


@then("ask who", drivers={"api": ["who"]}, outputs={"who": str})
def ask(ctx):
    """Ask."""
    return Result(0, outputs={"who": ctx.drivers.api.who()})


@then("use {token}", outputs={"kind": str})
def use(ctx, token: str | None):
    """Use."""
    return Result(0, outputs={"kind": "none" if token is None else str(len(token))})
'''
VARIABLE = "SKEIN_DRIVERS__API__TOKEN"
TOKEN = "hush-hush-hush"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "apis.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text(
        '[drivers.api]\nuse = "apis:HttpApi"\n\n[drivers.api_two]\nextends = "api"\n'
    )
    (tmp_path / "f.skein").write_text("FLOW: F\n  THEN ask who\n    AS [x]\n")
    for name in (VARIABLE, "SKEIN_DRIVERS__API_TWO__TOKEN", "SKEIN_CONFIG__TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_without_the_variable_the_setting_is_none(root: Path) -> None:
    planned = Skein(root).plan("f.skein")
    assert planned.problems == ()
    run = Skein(root).run("f.skein")
    assert run.status == "passed", run.explain()
    assert run.outputs("x") == {"who": "nobody"}
    assert run.dir is not None
    [job] = [json.loads(p.read_text()) for p in run.dir.rglob("job.json")]
    assert job["drivers"]["api"]["secret_settings"] == {} and VARIABLE not in job["env"]


def test_an_empty_variable_is_no_value(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "")
    assert Skein(root).run("f.skein").outputs("x") == {"who": "nobody"}


def test_with_the_variable_it_is_a_secret_like_any_other(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(VARIABLE, TOKEN)
    run = Skein(root).run("f.skein")
    assert run.outputs("x") == {"who": f"{len(TOKEN)} ***"} and run.dir is not None
    [job] = [json.loads(p.read_text()) for p in run.dir.rglob("job.json")]
    assert job["drivers"]["api"]["secret_settings"] == {"token": VARIABLE}
    assert VARIABLE in job["secret_names"]
    held = [p for p in run.dir.rglob("*") if p.is_file() and TOKEN.encode() in p.read_bytes()]
    assert held == []


def test_a_binding_takes_it_from_its_base(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "f.skein").write_text("FLOW: F\n  THEN ask who\n    AS [x]\n    WITH [api_two]\n")
    assert Skein(root).run("f.skein").outputs("x") == {"who": "nobody"}
    monkeypatch.setenv(VARIABLE, TOKEN)
    assert Skein(root).run("f.skein").outputs("x") == {"who": f"{len(TOKEN)} ***"}


def test_it_cannot_be_written_in_a_file(root: Path) -> None:
    (root / "config/drivers").mkdir(parents=True)
    (root / "config/drivers/api.yaml").write_text("token: abc\n")
    assert [p.code for p in Skein(root).plan("f.skein").problems] == ["C004"]


def test_skein_config_shows_it(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config", "api"]) == 0
    assert "drivers.api.token = null (default)" in capsys.readouterr().out


def test_a_project_setting(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "config").mkdir()
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\nclass Project(Settings):\n"
        '    token: str | None = setting(None, secret=True, doc="A token.")\n'
    )
    (root / "f.skein").write_text("FLOW: F\n  THEN use {config.token}\n    AS [x]\n")
    run = Skein(root).run("f.skein")
    assert run.status == "passed", (run.problems, run.explain())
    assert run.outputs("x") == {"kind": "none"}
    monkeypatch.setenv("SKEIN_CONFIG__TOKEN", TOKEN)
    assert Skein(root).run("f.skein").outputs("x") == {"kind": str(len(TOKEN))}
