"""A driver call that fails for a moment is made again, before the step fails."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main

DRIVERS = '''from skein import Driver, capability
from skein.sdk import DriverError


class Model(Driver):
    @capability(idempotent=True)
    def ask(self) -> int:
        """Fail twice, then answer."""
        asked = (self.store.get("asked") or 0) + 1
        self.store.put("asked", asked)
        if asked < 3:
            raise DriverError("busy", kind="unavailable")
        return asked
'''

STEPS = '''from skein import Result, Retry, then


@then("ask", drivers={"model": ["ask"]}, outputs={"asked": int, "attempt": int},
      retry=Retry(attempts=2, delay="10ms"))
def ask(ctx):
    """Ask."""
    return Result(0, outputs={"asked": ctx.drivers.model.ask(), "attempt": ctx.attempt})
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for folder in ("flows", "steps", "config/drivers"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "flows/f.skein").write_text("FLOW: F\n  THEN ask\n")
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "drivers.py").write_text(DRIVERS)
    (tmp_path / "skein.toml").write_text('[drivers.model]\nuse = "drivers:Model"\n')
    configure(tmp_path, "call_retry_max_wait_s: 0.01\n")
    return tmp_path


def configure(root: Path, text: str) -> None:
    (root / "config/drivers/model.yaml").write_text(text)


def metrics(run: Run) -> dict[str, float]:
    assert run.dir is not None
    found: dict[str, float] = json.loads((run.dir / "run.json").read_text())["metrics"]
    return found


def test_row_82_the_call_is_made_again_in_the_same_attempt(root: Path) -> None:
    run = Skein(root).run("flows/f.skein")
    assert run.status == "passed", run.explain()
    assert run.outputs("ask") == {"asked": 3, "attempt": 1}
    assert metrics(run) == {"driver_calls": 1, "driver_retries": 2}


def test_one_try_turns_it_off_and_the_step_retry_makes_a_new_call(root: Path) -> None:
    configure(root, "call_retries: 1\n")
    run = Skein(root).run("flows/f.skein")
    assert run.status == "failed"
    assert metrics(run) == {"driver_calls": 2, "driver_errors.unavailable": 2}


@pytest.mark.parametrize(
    "text", ["call_retries: 0\n", "call_retries: many\n", "call_retry_max_wait_s: -1\n"]
)
def test_a_wrong_value_is_a_problem(root: Path, text: str) -> None:
    configure(root, text)
    problems = Skein(root).plan("flows/f.skein").problems
    assert [problem.code for problem in problems] == ["C005"]


def test_config_lists_them(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root)
    assert main(["config", "drivers.model"]) == 0
    printed = capsys.readouterr().out
    assert "drivers.model.call_retries = 3 (default)" in printed
    assert "drivers.model.call_retry_max_wait_s = 0.01 (file)" in printed
