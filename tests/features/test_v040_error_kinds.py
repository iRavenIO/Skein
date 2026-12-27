"""The kind of a driver error is the reason of the failed line, and is counted."""

import json
from pathlib import Path

import pytest

from skein import Driver, ModelRefusal, capability
from skein.cli import main
from skein.sdk.driver import DriverError
from skein.testing import run_flow

STEPS = '''from skein import Result, Retry, then


@then("ask", drivers={"model": ["ask"]}, retry=Retry(attempts=3, delay="10ms"))
def ask(ctx):
    """Ask."""
    ctx.drivers.model.ask()
    return Result(0)
'''

DRIVERS = '''from skein import Driver, ModelRefusal, capability


class Model(Driver):
    @capability(read_only=True)
    def ask(self) -> str:
        """Answer."""
        raise ModelRefusal("I will not")
'''


class Model(Driver):
    def __init__(self, *errors: DriverError) -> None:
        self.errors = list(errors)
        self.asked = 0

    @capability(read_only=True)
    def ask(self) -> str:
        """Answer."""
        self.asked += 1
        if self.errors:
            raise self.errors.pop(0)
        return "yes"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for folder in ("flows", "steps"):
        (tmp_path / folder).mkdir()
    (tmp_path / "flows/f.skein").write_text("FLOW: F\n  THEN ask\n")
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "drivers.py").write_text(DRIVERS)
    (tmp_path / "skein.toml").write_text('[drivers.model]\nuse = "drivers:Model"\n')
    return tmp_path


def test_row_81_a_refusal_is_not_retried_and_is_counted(root: Path) -> None:
    model = Model(ModelRefusal("I will not"))
    run = run_flow("flows/f.skein", root=root, drivers={"model": model})
    assert run.status == "failed" and model.asked == 1
    assert run.failure is not None
    assert (run.failure.reason, run.failure.message) == ("refusal", "I will not")
    assert run.dir is not None
    metrics = json.loads((run.dir / "run.json").read_text())["metrics"]
    assert metrics == {"driver_calls": 1, "driver_errors.refusal": 1}


@pytest.mark.parametrize("kind", ["rate_limit", "timeout", "unavailable"])
def test_a_retryable_kind_is_retried_like_any_error(root: Path, kind: str) -> None:
    model = Model(DriverError("busy", kind=kind))
    run = run_flow("flows/f.skein", root=root, drivers={"model": model})
    assert run.status == "passed", run.explain()
    assert model.asked == 2


def test_the_summary_and_show_print_the_count(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root)
    assert main(["run", "flows/f.skein"]) == 1
    assert "driver_errors.refusal 1" in capsys.readouterr().out
    assert main(["show"]) == 0
    assert "driver errors: refusal 1" in capsys.readouterr().out
    assert main(["show", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)["metrics"]
    assert shown == {"driver_calls": 1, "driver_errors.refusal": 1}
