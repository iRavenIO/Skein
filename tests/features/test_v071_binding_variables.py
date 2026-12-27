"""The variables of the environment that a binding names (docs/17 · Variables of a binding)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main

DRIVER = '''import os

from skein import Driver, Settings, capability, setting


class Shell(Driver):
    @capability(read_only=True)
    def run(self) -> str:
        """What a command would see."""


class LocalShell(Shell):
    class Config(Settings):
        env: list[str] = setting([], variables=True, doc="What a command gets: NAME, NAME:secret.")

    def run(self) -> str:
        names = [entry.partition(":")[0] for entry in self.config.env]
        return " ".join(f"{name}={os.environ.get(name, 'unset')}" for name in names)
'''
STEPS = '''import os

from skein import Result, then

OUTPUTS = {"out": str, "seen": list}


def answer(ctx):
    seen = sorted(name for name in ctx.env if name in ("DEPLOY_KEY", "REGION"))
    return Result(0, outputs={"out": ctx.drivers.shell.run(), "seen": seen})


@then("run it", drivers={"shell": ["run"]}, outputs=OUTPUTS)
def run_it(ctx):
    """Run."""
    return answer(ctx)
'''
OWN = '''

@then("run it with a region", drivers={"shell": ["run"]}, outputs=OUTPUTS, env=["REGION"])
def run_it_with_a_region(ctx):
    """Run, and read the region."""
    return answer(ctx)
'''
KEY = "not-a-real-key"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "config/drivers", "flows"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "steps/own.py").write_text(STEPS.split("@then")[0] + OWN)
    (tmp_path / "shells.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text('[drivers.shell]\nuse = "shells:LocalShell"\n')
    (tmp_path / "flows/f.skein").write_text("FLOW: F\n  THEN run it\n    AS [x]\n")
    lists(tmp_path, "shell", '[REGION, "DEPLOY_KEY:secret"]')
    monkeypatch.setenv("REGION", "north")
    monkeypatch.setenv("DEPLOY_KEY", KEY)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def lists(root: Path, binding: str, names: str) -> None:
    (root / f"config/drivers/{binding}.yaml").write_text(f"env: {names}\n")


def go(root: Path, **more: Any) -> Run:
    return Skein(root, **more).run("flows/f.skein")


def job_of(run: Run) -> dict[str, Any]:
    assert run.dir is not None
    [job] = [json.loads(path.read_text()) for path in run.dir.rglob("job.json")]
    return dict(job)


def test_the_driver_gets_them_and_the_secret_is_masked(root: Path) -> None:
    run = go(root)
    assert run.status == "passed", (run.problems, run.explain())
    assert run.outputs("x")["out"] == "REGION=north DEPLOY_KEY=***"
    job = job_of(run)
    assert job["env"] == {"REGION": "REGION", "DEPLOY_KEY": "DEPLOY_KEY"}
    assert job["secret_names"] == ["DEPLOY_KEY"]
    assert run.dir is not None
    held = [p for p in run.dir.rglob("*") if p.is_file() and KEY.encode() in p.read_bytes()]
    assert held == []


def test_the_step_does_not_see_them(root: Path) -> None:
    assert go(root).outputs("x")["seen"] == []


def test_a_step_that_names_one_itself_sees_that_one(root: Path) -> None:
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN run it with a region\n    AS [x]\n")
    run = go(root)
    assert run.outputs("x") == {"out": "REGION=north DEPLOY_KEY=***", "seen": ["REGION"]}


def test_only_the_bindings_of_the_line_count(root: Path) -> None:
    (root / "skein.toml").write_text(
        '[drivers.shell]\nuse = "shells:LocalShell"\n[drivers.other]\nuse = "shells:LocalShell"\n'
    )
    lists(root, "other", "[NOT_SET_ANYWHERE]")
    assert go(root).status == "passed"
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN run it\n    WITH [other]\n")
    run = go(root)
    assert run.status == "invalid" and [p.code for p in run.problems] == ["P017"]


def test_a_missing_secret_stops_a_run_and_warns_in_a_check(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEPLOY_KEY")
    run = go(root)
    assert (run.status, run.exit_status, run.dir) == ("invalid", 2, None)
    [problem] = run.problems
    assert problem.code == "P017" and "DEPLOY_KEY" in problem.message
    assert "drivers.shell.env" in problem.message
    assert problem.location is not None and problem.location.file.endswith("shell.yaml")
    problems, warnings = Skein(root).check_all()
    assert problems == [] and [p.code for p in warnings] == ["P017"]


def test_a_missing_plain_variable_is_a_problem_in_a_check_too(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REGION")
    assert [p.code for p in go(root).problems] == ["P017"]
    assert [p.code for p in Skein(root).check_all()[0]] == ["P017"]


def test_a_secret_has_no_default_in_the_project(root: Path) -> None:
    with (root / "skein.toml").open("a") as file:
        file.write('[env]\nDEPLOY_KEY = "x"\nREGION = "south"\n')
    [problem] = go(root).problems
    assert problem.code == "P027" and "DEPLOY_KEY" in problem.message


@pytest.mark.parametrize("entry", ["A-B", "NAME:hidden", "1A", "NAME:", "A=b", ""])
def test_an_entry_that_is_no_name(root: Path, entry: str) -> None:
    lists(root, "shell", json.dumps([entry]))
    [problem] = go(root).problems
    assert problem.code == "C005" and repr(entry) in problem.message


def test_from_an_env_file(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEPLOY_KEY")
    (root / "keys.env").write_text(f"DEPLOY_KEY={KEY}\n")
    run = go(root, env_file=root / "keys.env")
    assert run.outputs("x")["out"] == "REGION=north DEPLOY_KEY=***"


def test_a_name_that_is_secret_once_is_secret(root: Path) -> None:
    lists(root, "shell", '["DEPLOY_KEY:secret", DEPLOY_KEY]')
    assert go(root).outputs("x")["out"] == "DEPLOY_KEY=*** DEPLOY_KEY=***"


def test_a_binding_that_extends_another_has_its_list(root: Path) -> None:
    with (root / "skein.toml").open("a") as file:
        file.write('[drivers.two]\nextends = "shell"\n')
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN run it\n    AS [x]\n    WITH [two]\n")
    assert go(root).outputs("x")["out"] == "REGION=north DEPLOY_KEY=***"
    lists(root, "two", "[REGION]")
    assert go(root).outputs("x")["out"] == "REGION=north"


def test_a_fake_needs_none(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEPLOY_KEY")
    (root / "fake.yaml").write_text("answers:\n  run: scripted\n")
    assert main(["run", "flows/f.skein", "--driver", "shell=fake:fake.yaml"]) == 0


def test_skein_config_shows_the_names_and_what_is_missing(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["config", "shell"]) == 0
    out = capsys.readouterr().out
    assert 'drivers.shell.env = ["REGION", "DEPLOY_KEY:secret"] (file)' in out and KEY not in out
    monkeypatch.delenv("DEPLOY_KEY")
    assert main(["config", "shell"]) == 2
