from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Driver, capability
from skein.env.config import DriverBinding, load_config
from skein.model.plan import Problem
from skein.registry import Registry
from skein.registry.bindings import resolve_driver
from skein.registry.discover import load_step_source
from skein.sdk.loading import load_folder


def project(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/work.py").write_text(
        'from skein import then\n@then("work {value:int}")\n'
        'def work(ctx, value):\n    """Do the work."""\n'
    )
    (tmp_path / "skein.toml").write_text('[steps.work]\nneeds=["gpu"]\n')
    return tmp_path


def test_folder_discovery_registry_and_overrides(tmp_path: Path) -> None:
    root = project(tmp_path)
    registry = Registry(load_config(root), root)
    assert not registry.problems
    assert registry.sources.all()[0].needs == ("gpu",)
    assert registry.keyword_table()["THEN"] == "task"
    assert registry.executors["local"].name == "local"
    assert set(registry.executor_types) == {"local", "inline", "remote-test"}
    assert "Do the work." in [entry["description"] for entry in registry.catalog()]
    assert list(registry.sources.candidates("wait"))[0][1] == []


def test_broken_files_are_collected_without_losing_valid_steps(tmp_path: Path) -> None:
    root = project(tmp_path)
    (root / "steps/broken.py").write_text('raise RuntimeError("broken module")')
    (root / "steps/_ignored.py").write_text('raise RuntimeError("ignored")')
    errors: list[Problem] = []
    steps = load_step_source("steps/", root, errors)
    assert len(steps) == 1 and len(errors) == 1
    assert "broken module" in errors[0].message
    location = errors[0].location
    assert location is not None
    assert location.file.endswith("broken.py")
    assert load_folder(root / "missing", root)[1]


def test_distribution_source_and_source_order(tmp_path: Path, monkeypatch: Any) -> None:
    root = project(tmp_path)
    (root / "packaged.py").write_text(
        'from skein import then\n@then("work {value:int}")\n'
        'def packaged_work(ctx,value):\n    """Packaged work."""\n'
    )
    entry = EntryPoint("steps", "packaged", "skein.steps")

    class FakeEntry:
        dist = SimpleNamespace(name="test-package")
        value = entry.value

    monkeypatch.setattr("skein.registry.discover.entry_points", lambda **kwargs: [FakeEntry()])
    assert load_step_source("test-package", root)[0].name == "packaged_work"


def test_unknown_override_and_missing_distribution(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("[steps.missing]\nneeds=[]\n")
    assert Registry(load_config(tmp_path), tmp_path).problems
    with pytest.raises(ValueError, match="no skein.steps"):
        load_step_source("missing-package", tmp_path)


def test_fake_binding_uses_explicit_contract(tmp_path: Path) -> None:
    (tmp_path / "service.py").write_text(
        "from skein import Driver, capability\nclass Service(Driver):\n"
        "    @capability(read_only=True)\n    def read(self, key: str) -> int: ...\n"
    )
    (tmp_path / "answers.yaml").write_text("answers:\n  read: 42\n")
    binding = DriverBinding("fake:answers.yaml", contract="service:Service")
    factory = resolve_driver(binding, tmp_path)
    driver: Any = factory()
    assert driver.read("x") == 42


def test_driver_modules_do_not_leak_between_projects(tmp_path: Path) -> None:
    from skein.sdk.loading import load_symbol

    for index in range(2):
        root = tmp_path / str(index)
        root.mkdir()
        (root / "shared_service.py").write_text(f"class Service:\n    value = {index}\n")
        service: Any = load_symbol("shared_service:Service", root)
        assert service.value == index


class InstalledService(Driver):
    @capability(read_only=True)
    def read(self, key: str) -> int:
        raise NotImplementedError


def installed_drivers(monkeypatch: pytest.MonkeyPatch, *loaded: Any) -> None:
    from importlib.metadata import entry_points as real

    def fake_entry_points(**kwargs: Any) -> Any:
        if kwargs.get("group") == "skein.drivers":
            return [
                SimpleNamespace(name=name, load=lambda value=value: value) for name, value in loaded
            ]
        return real(**kwargs)

    monkeypatch.setattr("skein.registry.discover.entry_points", fake_entry_points)


def test_the_skein_drivers_entry_point_group_gives_installed_contracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path)
    installed_drivers(monkeypatch, ("service", InstalledService))
    registry = Registry(load_config(root), root)
    assert not registry.problems
    assert [(name, d.name.split(":")[-1]) for name, d in registry.installed.items()] == [
        ("service", "InstalledService")
    ]
    assert registry.contracts == {}  # nothing is bound by installing a package


def test_a_broken_driver_entry_point_is_a_project_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path)
    installed_drivers(monkeypatch, ("odd", int))
    registry = Registry(load_config(root), root)
    assert any("odd" in problem.message for problem in registry.problems)
