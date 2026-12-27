"""A parameter `{x:any}` takes a literal as text and a reference unchanged (docs/05)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from skein.testing import run_flow

STEPS = '''from skein import File, Result, given, when


@given("a file", outputs={"file": File})
def a_file(ctx) -> Result:
    """Write a file."""
    path = ctx.workdir / "a.json"
    path.write_text("[]")
    return Result(0, outputs={"file": File(path)})


@when("{x:any} is shown", outputs={"kind": "text", "value": "text"})
def shown(ctx, x) -> Result:
    """Show a value."""
    return Result(0, outputs={"kind": type(x).__name__, "value": getattr(x, "path", x) and str(x)})
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text(
        '[use]\nsteps = ["steps/"]\n\n[[config.labels]]\nlabel = "bug"\n'
    )
    return tmp_path


@pytest.mark.parametrize(
    ("written", "kind", "value"),
    [
        ("bug, billing", "str", "bug, billing"),
        ("{config.labels}", "list", "[{'label': 'bug'}]"),
        ("{input.names}", "list", "['a', 'b']"),
        ("{input.text}", "str", "a, b"),
        ("{f.file}", "File", "a.json"),
    ],
)
def test_a_literal_is_text_and_a_reference_keeps_its_type(
    root: Path, written: str, kind: str, value: str
) -> None:
    feature = root / "flows/f.skein"
    feature.write_text(
        f"FLOW: F\n  GIVEN a file\n    AS [f]\n  WHEN {written} is shown\n    AS [s]\n"
    )
    inputs: dict[str, Any] = {"names": ["a", "b"], "text": "a, b"}
    given = {k: v for k, v in inputs.items() if f"input.{k}" in written}
    run = run_flow(feature, given, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("s")["kind"] == kind and value in run.outputs("s")["value"]
