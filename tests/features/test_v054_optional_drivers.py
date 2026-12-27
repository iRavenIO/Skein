"""A step with a driver that the project need not bind (docs/05 · Fields)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from skein import Then, When
from skein.testing import run_flow

DRIVERS = '''from skein import Driver, capability


class Notes(Driver):
    @capability(read_only=True)
    def read(self, key: str) -> str:
        """The text under a key."""


class LocalNotes(Notes):
    def read(self, key: str) -> str:
        return key.upper()
'''
STEPS = '''from skein import Result, when


@when(
    "a note is read",
    drivers={"notes": ["read"], "other": ["read"]},
    optional_drivers=["notes", "other"],
    outputs={"text": "text"},
    cache=True,
)
def note(ctx) -> Result:
    """Read a note with the first driver that is bound."""
    for name in ("notes", "other"):
        if name in ctx.drivers:
            return Result(0, outputs={"text": name + getattr(ctx.drivers, name).read("a")})
    return Result.fail("bind notes or other")
'''


def project(root: Path, *bound: str) -> Path:
    for name, text in {"optional_notes.py": DRIVERS, "steps/note.py": STEPS}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    tables = "".join(f'\n[drivers.{n}]\nuse = "optional_notes:LocalNotes"\n' for n in bound)
    (root / "skein.toml").write_text(
        '[skein]\nflows = "flows/"\n\n[use]\nsteps = ["steps/"]\n' + tables, encoding="utf-8"
    )
    (root / "flows").mkdir(exist_ok=True)
    return root


def run(root: Path, more: str = "") -> Any:
    feature = root / "flows" / "one.skein"
    feature.write_text(f"FLOW: One\n\n  WHEN a note is read\n{more}    AS [n]\n", "utf-8")
    return run_flow(feature, root=root)


@pytest.mark.parametrize(
    ("bound", "text"),
    [(["notes"], "notesA"), (["other"], "otherA"), (["notes", "other"], "notesA")],
)
def test_the_step_uses_what_is_bound(tmp_path: Path, bound: list[str], text: str) -> None:
    result = run(project(tmp_path, *bound))
    assert result.status == "passed", result.explain()
    assert result.outputs("n") == {"text": text}


def test_without_any_the_step_decides(tmp_path: Path) -> None:
    result = run(project(tmp_path))
    assert result.status == "failed" and "bind notes or other" in result.explain()


def test_a_binding_named_with_with_must_exist(tmp_path: Path) -> None:
    result = run(project(tmp_path, "other"), "    WITH [nothing]\n")
    assert [p.code for p in result.problems] == ["P015", "P032"]  # and so not safe


def test_the_names_are_names_of_drivers() -> None:
    class Wrong(When):
        """Do something."""

        pattern = "something is done"
        optional_drivers = ["notes"]

        def run(self, ctx: Any) -> None: ...

    with pytest.raises(TypeError, match="optional_drivers"):
        Wrong.to_def()


def test_a_step_without_the_field_keeps_its_hash() -> None:
    from skein.model.serialize import to_json

    class Plain(Then):
        """Check something."""

        pattern = "something is right"

        def run(self, ctx: Any) -> None: ...

    assert "optional_drivers" not in to_json(Plain.to_def())
