"""The public names of `skein.api` and the methods of `Skein`, and where the code lives."""

from pathlib import Path

import skein.api
from skein.api import Skein

NAMES = [
    "ConfigEntry",
    "ConfigReport",
    "Description",
    "PlanResult",
    "ProjectUses",
    "Run",
    "Skein",
]
METHODS = [
    "catalog",
    "check",
    "clear_cache",
    "config_report",
    "describe",
    "environment",
    "export",
    "feature_key",
    "flows",
    "input_values",
    "last_run",
    "list_runs",
    "lock",
    "plan",
    "probe",
    "problems",
    "rerun",
    "runs_of",
    "resolve_stop",
    "scope_at",
    "resume",
    "run",
    "runs_dir",
    "show",
    "source_files",
    "step",
    "steps_of",
    "triggers",
    "uses",
]


def test_the_public_names_stay() -> None:
    assert skein.api.__all__ == NAMES
    assert all(hasattr(skein.api, name) for name in NAMES)


def test_the_methods_of_a_project_stay() -> None:
    assert [name for name in METHODS if not hasattr(Skein, name)] == []


def test_the_package_module_holds_no_logic() -> None:
    folder = Path(skein.api.__file__).parent
    text = (folder / "__init__.py").read_text()
    assert "def " not in text and "class " not in text
    sizes = {p.name: len(p.read_text().splitlines()) for p in folder.glob("*.py")}
    assert max(sizes.values()) <= 330, sizes
