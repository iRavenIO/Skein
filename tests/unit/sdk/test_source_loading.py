"""A step runs the code that is in its file, whatever a `.pyc` of it says (docs/05)."""

from __future__ import annotations

import importlib.util
import os
import py_compile
import sys
from pathlib import Path

import pytest

from skein.registry import project as settings_schema
from skein.sdk.loading import load_folder, load_symbol, project_path

STEP = """from skein import then
from helpers_{n}.values import HELPER

OWN = "old"


@then("say {n}")
def say(ctx):
    return None
"""


@pytest.fixture(autouse=True)
def bytecode_is_written(monkeypatch: pytest.MonkeyPatch) -> None:
    """As in a normal Python: only then can Skein leave a `.pyc` behind."""
    monkeypatch.setattr(sys, "dont_write_bytecode", False)


def put(root: Path, name: str, text: str) -> Path:
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    return file


def compiled(file: Path) -> Path:
    return Path(importlib.util.cache_from_source(str(file)))


def change_unseen(file: Path) -> None:
    """Compile the file, then change `old` to `new`: the size and the time stay, so the
    `.pyc` still looks right."""
    py_compile.compile(str(file), doraise=True)
    before = file.stat()
    file.write_text(file.read_text().replace('"old"', '"new"'))
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert file.stat().st_size == before.st_size


def say_module(root: Path) -> object:
    steps, problems = load_folder(root / "steps", root)
    assert not problems, problems
    return sys.modules[steps[0].__module__]


def test_a_step_file_and_its_helper_run_their_source(tmp_path: Path) -> None:
    step_file = put(tmp_path, "steps/s.py", STEP.format(n="a"))
    helper = put(tmp_path, "helpers_a/values.py", 'HELPER = "old"\n')
    change_unseen(step_file)
    change_unseen(helper)

    module = say_module(tmp_path)

    assert (module.OWN, module.HELPER) == ("new", "new")  # type: ignore[attr-defined]


def test_a_relative_import_and_a_package_run_their_source(tmp_path: Path) -> None:
    init = put(tmp_path, "pack_b/__init__.py", 'from .inner import INNER\nOWN = "old"\n')
    inner = put(tmp_path, "pack_b/inner.py", 'INNER = "old"\n')
    change_unseen(init)
    change_unseen(inner)

    assert load_symbol("pack_b:OWN", tmp_path) == "new"
    assert load_symbol("pack_b:INNER", tmp_path) == "new"


def test_the_settings_schema_runs_its_source(tmp_path: Path) -> None:
    schema = put(tmp_path, "config/schema.py", 'class Settings:\n    pass\n\n\nOWN = "old"\n')
    helper = put(tmp_path, "helpers_c.py", 'HELPER = "old"\n')
    schema.write_text("from helpers_c import HELPER\n" + schema.read_text())
    change_unseen(schema)
    change_unseen(helper)

    with project_path(tmp_path):
        module = settings_schema.schema_module(schema)

    assert (module.OWN, module.HELPER) == ("new", "new")


def test_no_pyc_of_the_project_is_written(tmp_path: Path) -> None:
    put(tmp_path, "steps/s.py", STEP.format(n="d"))
    put(tmp_path, "helpers_d/values.py", 'HELPER = "old"\n')

    say_module(tmp_path)

    assert not list(tmp_path.rglob("*.pyc"))


def test_a_virtual_environment_in_the_project_keeps_its_pyc(tmp_path: Path) -> None:
    site = tmp_path / ".venv/lib/python3.12/site-packages"
    put(site, "installed_e.py", 'OWN = "old"\n')
    with project_path(tmp_path):
        sys.path.insert(0, str(site))
        try:
            importlib.import_module("installed_e")
        finally:
            sys.path.remove(str(site))

    assert compiled(site / "installed_e.py").is_file()


@pytest.mark.parametrize("folder", ["helpers_f", "helpers_g/deep"])
def test_a_helper_changed_in_one_process_is_loaded_again(tmp_path: Path, folder: str) -> None:
    name = folder.replace("/", ".")
    helper = put(tmp_path, f"{folder}/values.py", 'HELPER = "old"\n')
    put(tmp_path, "steps/s.py", STEP.format(n="f").replace("helpers_f", name))
    assert say_module(tmp_path).HELPER == "old"  # type: ignore[attr-defined]
    change_unseen(helper)

    assert say_module(tmp_path).HELPER == "new"  # type: ignore[attr-defined]


def test_an_unchanged_helper_stays_loaded(tmp_path: Path) -> None:
    put(tmp_path, "helpers_h/values.py", 'HELPER = "old"\n')
    first = load_symbol("helpers_h.values:HELPER", tmp_path)
    module = sys.modules["helpers_h.values"]

    assert load_symbol("helpers_h.values:HELPER", tmp_path) == first
    assert sys.modules["helpers_h.values"] is module
