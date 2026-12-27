"""An output with a rule string may be empty, unless the rule says `required` (docs/05)."""

from __future__ import annotations

from pathlib import Path

import pytest

from skein.testing import run_flow


@pytest.mark.parametrize(
    ("rule", "status"),
    [
        ('"number|min:0|max:1"', "passed"),
        ('"required|number"', "failed"),
        ("float", "failed"),
    ],
)
def test_none_as_an_output(tmp_path: Path, rule: str, status: str) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(
        "from skein import Result, when\n\n\n"
        f'@when("it is measured", outputs={{"value": {rule}}})\n'
        "def measured(ctx) -> Result:\n"
        '    """Give nothing."""\n'
        '    return Result(0, outputs={"value": None})\n'
    )
    (tmp_path / "skein.toml").write_text('[use]\nsteps = ["steps/"]\n')
    feature = tmp_path / "f.skein"
    feature.write_text("FLOW: F\n  WHEN it is measured\n    AS [m]\n")
    run = run_flow(feature, root=tmp_path)
    assert run.status == status, run.explain()
    if status == "passed":
        assert run.outputs("m") == {"value": None}
