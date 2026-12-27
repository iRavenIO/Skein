"""`--driver name=fake:FILE` on a binding that has only `use`."""

from pathlib import Path

import pytest

from skein.cli import main

DRIVERS = '''from skein import Driver, capability


class Model(Driver):
    @capability(read_only=True)
    def ask(self, prompt: str) -> str:
        """Answer."""
        raise RuntimeError("the real model was asked")
'''

STEPS = '''from skein import Result, then


@then("ask {prompt}", drivers={"model": ["ask"]}, outputs={"text": str})
def ask(ctx, prompt):
    """Ask."""
    return Result(0, outputs={"text": ctx.drivers.model.ask(prompt)})
'''


def test_row_78_a_fake_replaces_a_binding_without_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for folder in ("flows", "steps"):
        (tmp_path / folder).mkdir()
    (tmp_path / "flows/f.skein").write_text('FLOW: F\n  THEN ask "why"\n')
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "drivers.py").write_text(DRIVERS)
    (tmp_path / "skein.toml").write_text('[drivers.model]\nuse = "drivers:Model"\n')
    (tmp_path / "answers.yaml").write_text("answers:\n  ask: because\n")
    monkeypatch.chdir(tmp_path)
    assert main(["run", "flows/f.skein", "--driver", "model=fake:answers.yaml"]) == 0
    assert main(["run", "flows/f.skein"]) == 1
