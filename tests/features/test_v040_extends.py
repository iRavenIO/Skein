"""Two bindings of one driver with one key (docs/17 · One binding from another)."""

from pathlib import Path

import pytest

from skein import Skein
from tests.unit.registry.test_extends import DRIVER, FAST, SMART

STEPS = '''from skein import Result, then


@then("ask", drivers={"model": ["ask"]}, outputs={"answer": str})
def ask(ctx):
    """Ask. The key is a secret, so the output does not show it."""
    model, key, limit = ctx.drivers.model.ask("hi").split()
    return Result(0, outputs={"answer": f"{model} {len(key)} {limit}"})
'''


def test_row_99_one_key_for_two_bindings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "config/drivers").mkdir(parents=True)
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "models.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text(FAST + SMART)
    (tmp_path / "config/drivers/fast.yaml").write_text("model: small\n")
    (tmp_path / "config/drivers/smart.yaml").write_text("model: large\n")
    (tmp_path / "f.skein").write_text(
        "FLOW: F\n  THEN ask\n    WITH [fast]\n    AS [a]\n"
        "  THEN ask\n    WITH [smart]\n    AS [b]\n"
    )
    monkeypatch.setenv("SKEIN_DRIVERS__FAST__API_KEY", "hush-hush")
    run = Skein(tmp_path).run("f.skein")
    assert run.status == "passed", run.explain()
    assert run.outputs("a")["answer"] == "small 9 5"
    assert run.outputs("b")["answer"] == "large 9 5"
