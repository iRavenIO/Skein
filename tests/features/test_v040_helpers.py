"""Step files share code in `steps/_<name>.py` (docs/05 · Helper modules)."""

from pathlib import Path

from skein import Skein

STEP = '''from skein import Result, then
from steps._shared import GREETING


@then("greet {name}", outputs={"text": str})
def greet(ctx, name):
    """Greet."""
    return Result(0, outputs={"text": f"{GREETING} {name}"})
'''


def test_row_88_a_step_uses_a_helper_module(tmp_path: Path) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/greet.py").write_text(STEP)
    (tmp_path / "steps/_shared.py").write_text('GREETING = "hello"\n')
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "f.skein").write_text("FLOW: F\n  THEN greet you\n    AS [x]\n")
    sk = Skein(tmp_path)
    result = sk.run("f.skein", executor="local")
    assert result.status == "passed", result.explain()
    assert result.outputs("x") == {"text": "hello you"}
    assert sk.check_all(tmp_path) == ([], [])
