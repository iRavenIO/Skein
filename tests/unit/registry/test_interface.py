"""T12.8: a package declares SKEIN_INTERFACE; the registry compares it with the core's."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import skein
from skein import Driver, capability
from skein.registry.discover import load_driver_contracts, load_step_source
from skein.registry.interface import interface_problem


class Service(Driver):
    @capability(read_only=True)
    def read(self, key: str) -> int:
        raise NotImplementedError


def package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, interface: str | None
) -> str:
    """A package `name` on sys.path whose __init__ declares `interface` (None: nothing)."""
    folder = tmp_path / name
    folder.mkdir()
    text = "" if interface is None else f"SKEIN_INTERFACE = {interface}\n"
    (folder / "__init__.py").write_text(text)
    (folder / "work.py").write_text(
        'from skein import then\n@then("work {value:int}")\n'
        'def work(ctx, value):\n    """Do the work."""\n'
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    return name


def test_the_core_has_an_interface_number() -> None:
    assert skein.INTERFACE == 0


def test_a_package_with_the_right_number_is_fine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = package(tmp_path, monkeypatch, "iface_ok", "0")
    assert interface_problem(name) is None


def test_a_missing_number_is_r008(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    name = package(tmp_path, monkeypatch, "iface_missing", None)
    problem = interface_problem(name)
    assert problem is not None and problem.code == "R008"
    assert "iface_missing" in problem.message and "SKEIN_INTERFACE" in problem.message
    assert problem.hint is not None and "SKEIN_INTERFACE = 0" in problem.hint
    assert problem.location is not None and problem.location.file.endswith("__init__.py")


@pytest.mark.parametrize(("number", "advice"), [("1", "Upgrade skein"), ("-1", "to a 0.x release")])
def test_a_different_number_is_r008_with_both_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, number: str, advice: str
) -> None:
    name = package(
        tmp_path, monkeypatch, f"iface_other_{'m' if number.startswith('-') else 'p'}", number
    )
    problem = interface_problem(name)
    assert problem is not None and problem.code == "R008"
    assert f"interface {number}" in problem.message and "interface 0" in problem.message
    assert problem.hint is not None and advice in problem.hint


def test_a_package_that_does_not_import_is_left_to_its_loader(tmp_path: Path) -> None:
    assert interface_problem("no_such_package_at_all") is None


def test_a_step_package_with_the_wrong_number_is_not_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = package(tmp_path, monkeypatch, "iface_steps", "1")
    entry = SimpleNamespace(dist=SimpleNamespace(name="iface-steps"), value=f"{name}.work")
    monkeypatch.setattr("skein.registry.discover.entry_points", lambda **kwargs: [entry])
    problems: list[Any] = []
    assert load_step_source("iface-steps", tmp_path, problems) == []
    assert [p.code for p in problems] == ["R008"]


def test_a_step_package_with_the_right_number_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = package(tmp_path, monkeypatch, "iface_steps_ok", "0")
    entry = SimpleNamespace(dist=SimpleNamespace(name="iface-steps-ok"), value=f"{name}.work")
    monkeypatch.setattr("skein.registry.discover.entry_points", lambda **kwargs: [entry])
    assert [d.name for d in load_step_source("iface-steps-ok", tmp_path)] == ["work"]


def test_a_driver_package_with_the_wrong_number_is_not_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = package(tmp_path, monkeypatch, "iface_driver", None)
    loaded: list[str] = []

    def load() -> type[Service]:
        loaded.append("x")
        return Service

    entry = SimpleNamespace(name="service", value=f"{name}:Service", load=load)
    monkeypatch.setattr("skein.registry.discover.entry_points", lambda **kwargs: [entry])
    problems: list[Any] = []
    assert load_driver_contracts(problems) == {}
    assert [p.code for p in problems] == ["R008"] and loaded == []


def test_a_project_folder_of_steps_is_not_checked(tmp_path: Path) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/work.py").write_text(
        'from skein import then\n@then("work {value:int}")\n'
        'def work(ctx, value):\n    """Do the work."""\n'
    )
    problems: list[Any] = []
    assert [d.name for d in load_step_source("steps/", tmp_path, problems)] == ["work"]
    assert problems == []
