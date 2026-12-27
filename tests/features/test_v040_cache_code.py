"""A change of a step's code is a cache miss, and `show` names the cause (docs/05)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main
from tests.support.keyed_model import VARIABLE, keyed_project

WORK = '''import os

from skein import Result, then
from steps._shared import SUFFIX


@then("work on {text} with {data:file}", outputs={"out": str}, cache=True, env=["MODE"])
def work(ctx, text, data):
    """Work."""
    return Result(0, outputs={"out": text + SUFFIX})
'''
OTHER = '''from skein import then


@then("something else")
def other(ctx):
    """Nothing."""
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/work.py").write_text(WORK)
    (tmp_path / "steps/_shared.py").write_text('SUFFIX = "!"\n')
    (tmp_path / "steps/other.py").write_text(OTHER)
    (tmp_path / "skein.toml").write_text('[env]\nMODE = "a"\n')
    (tmp_path / "data").mkdir()
    (tmp_path / "data/d.txt").write_text("d")
    (tmp_path / "f.skein").write_text(
        "FLOW: F\n  THEN work on {input.text} with data/d.txt\n    AS [x]\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MODE", raising=False)
    return tmp_path


def run(root: Path, text: str = "a") -> Run:
    found = Skein(root).run("f.skein", inputs={"text": text})
    assert found.status == "passed", found.explain()
    return found


def state(found: Run) -> tuple[bool, str | None]:
    result = found.executions[0]["attempts"][0]["result"]
    return bool(result.get("cached")), result.get("cache_miss")


@pytest.mark.own_executor
def test_row_87_the_code_of_a_step_is_in_the_key(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert state(run(root)) == (False, None)
    assert state(run(root)) == (True, None)
    path = root / "steps/work.py"
    path.write_text(path.read_text().replace("text + SUFFIX", '"new " + text + SUFFIX'))
    found = run(root)
    assert state(found) == (False, "code changed (steps/work.py)")
    assert found.outputs("x") == {"out": "new a!"}
    assert found.id is not None
    for arguments in ([found.id], [found.id, "x"]):
        assert main(["show", *arguments]) == 0
        assert "cache miss: code changed (steps/work.py)" in capsys.readouterr().out
    assert main(["show", found.id, "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)["executions"][0]
    assert shown["cache_miss"] == "code changed (steps/work.py)"


@pytest.mark.own_executor
def test_a_helper_counts_and_another_step_does_not(root: Path) -> None:
    run(root)
    (root / "steps/other.py").write_text(OTHER + "\n# changed\n")
    assert state(run(root)) == (True, None)
    (root / "steps/_shared.py").write_text('SUFFIX = "??"\n')  # another size: see .pyc
    found = run(root)
    assert state(found) == (False, "code changed (steps/_shared.py)")
    assert found.outputs("x") == {"out": "a??"}


@pytest.mark.own_executor
def test_a_changed_input_and_environment(root: Path) -> None:
    run(root)
    (root / "data/d.txt").write_text("e")
    assert state(run(root)) == (False, "input changed (data/d.txt)")
    (root / "skein.toml").write_text('[env]\nMODE = "b"\n')
    assert state(run(root)) == (False, "environment changed")
    # Another text is another question: there was no earlier result to compare with.
    assert state(run(root, "b")) == (False, None)


@pytest.mark.own_executor
def test_a_changed_setting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(VARIABLE, "key")
    keyed_project(tmp_path)
    steps = tmp_path / "steps/s.py"
    old = '{"model": ["ask"]},'
    steps.write_text(steps.read_text().replace(old, f"{old} cache=True,"))
    settings = tmp_path / "config/drivers/model.yaml"

    def second() -> tuple[bool, str | None]:
        sk = Skein(tmp_path)
        found = sk.run("flows/f.skein")
        assert found.status == "passed", found.explain()
        result = found.executions[1]["attempts"][0]["result"]
        return bool(result.get("cached")), result.get("cache_miss")

    assert [second(), second()] == [(False, None), (True, None)]
    settings.write_text("model: y\n")
    assert second() == (False, "settings changed (model)")
