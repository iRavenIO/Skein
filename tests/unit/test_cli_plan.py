import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.binding import Literal


@pytest.fixture
def project(tmp_path: Path, monkeypatch: Any) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "skein.toml").write_text(
        '[executors.local]\ntype="local"\noffers=["gpu"]\n[executors.local.tags.gpu]\nworkers=2\n'
    )
    (tmp_path / "steps/work.py").write_text(
        'from skein import then\n@then("work {value:int}", needs=["gpu"])\n'
        'def work(ctx, value):\n    """Do the work."""\n'
        '    raise AssertionError("planning must not run steps")\n'
    )
    (tmp_path / "flows/work.skein").write_text(
        "FLOW: Work\n  SCENARIO: Main\n    THEN work {input.value}\n"
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_plan_inputs_placement_and_lock(project: Path, capsys: Any) -> None:
    assert main(["plan", "flows/work.skein", "--input", "value=42", "--lock"]) == 0
    output = capsys.readouterr().out
    assert "Required inputs: value" in output
    assert "Placement: line | step | executor instance | tags | settings" in output
    assert 'local | gpu (step) | {"workers": 2}' in output
    assert "Accepted, not enforced: gpu" in output
    assert (project / "skein.lock").is_file()
    assert main(["check", "flows"]) == 0
    result = Skein(project).plan("flows/work.skein", {"value": 42})
    assert not result.problems and result.lines and result.plan is not None and result.plan.hash


def test_missing_input_and_file_are_problems(project: Path, capsys: Any) -> None:
    assert main(["plan", "flows/work.skein"]) == 2
    output = capsys.readouterr().err
    assert "work.skein:3:5: input value was not given" in output
    assert "  Run it with --input value=<value>." in output
    assert main(["plan", "missing.skein"]) == 2
    assert "cannot read" in capsys.readouterr().err
    assert main(["check", "missing"]) == 2
    assert "no flow files found" in capsys.readouterr().err


def test_check_reports_all_features(project: Path, capsys: Any) -> None:
    for name in ("a", "b"):
        (project / f"flows/{name}.skein").write_text(
            f"FLOW: {name}\n  SCENARIO: Main\n    THEN unknown {name}\n"
        )
    assert main(["check", "flows"]) == 2
    output = capsys.readouterr().err
    assert "a.skein:3:5:" in output and "b.skein:3:5:" in output


def test_strict_import_scan(project: Path, capsys: Any) -> None:
    path = project / "steps/work.py"
    path.write_text(path.read_text() + "\nimport urllib.parse\n")
    assert main(["check", "flows"]) == 0
    assert main(["check", "flows", "--strict"]) == 2
    assert "step module imports urllib.parse directly" in capsys.readouterr().err


@pytest.mark.parametrize("category", ["steps", "drivers", "kinds", "executors"])
def test_list_json(project: Path, capsys: Any, category: str) -> None:
    assert main(["list", category, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list)
    if category != "drivers":
        assert data
    assert main(["list", category]) == 0


def test_invalid_input_syntax(project: Path) -> None:
    with pytest.raises(SystemExit) as error:
        main(["plan", "flows/work.skein", "--input", "value"])
    assert error.value.code == 2


def test_shell_inputs_and_lock_errors(project: Path, monkeypatch: Any, capsys: Any) -> None:
    config = project / "skein.toml"
    config.write_text(config.read_text() + '\n[inputs.env]\nvalue="WORK_VALUE"\n')
    monkeypatch.setenv("WORK_VALUE", "42")
    assert main(["plan", "flows/work.skein"]) == 0
    (project / "skein.lock").write_text("not valid toml")
    assert main(["check", "flows"]) == 2
    assert "cannot read skein.lock" in capsys.readouterr().err
    assert main(["plan", "flows/work.skein", "--lock"]) == 2
    assert "cannot write skein.lock" in capsys.readouterr().err


def test_a_missing_literal_file_outside_the_project_is_p037(project: Path) -> None:
    (project / "steps/work.py").write_text(
        'from skein import then\n@then("read {path:file}")\n'
        'def read(ctx, path):\n    """Read a file."""\n'
    )
    feature = project / "flows/work.skein"
    feature.write_text("FLOW: Work\n  SCENARIO: Main\n    THEN read ../outside.txt\n")
    assert "P037" in {p.code for p in Skein(project).plan(feature).problems}


def test_missing_configuration(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["list", "steps"]) == 2
    assert "cannot load skein.toml" in capsys.readouterr().err


def test_file_globs_expand_and_report_broken_links(project: Path) -> None:
    (project / "steps/work.py").write_text(
        'from skein import then\n@then("read {paths:files}")\n'
        'def read(ctx, paths):\n    """Read files."""\n'
    )
    (project / "b.txt").write_text("b")
    (project / "a.txt").write_text("a")
    feature = project / "flows/work.skein"
    feature.write_text("FLOW: Work\n  SCENARIO: Main\n    THEN read *.txt\n")
    result = Skein(project).plan(feature)
    assert not result.problems
    paths = result.lines[0].params["paths"]
    assert isinstance(paths, Literal)
    assert paths.value == ["a.txt", "b.txt"]
    (project / "escape.txt").symlink_to(project.parent / f"{project.name}-outside.txt")
    assert "P037" in {p.code for p in Skein(project).plan(feature).problems}
    (project.parent / f"{project.name}-outside.txt").write_text("c")
    result = Skein(project).plan(feature)
    assert not result.problems
    assert result.lines[0].params["paths"] == Literal(["a.txt", "b.txt", "escape.txt"])


def test_list_drivers_shows_installed_contracts(
    project: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from importlib.metadata import entry_points as real

    from skein import Driver, capability

    class Installed(Driver):
        @capability(read_only=True)
        def read(self, key: str) -> int:
            raise NotImplementedError

    def fake_entry_points(**kwargs: Any) -> Any:
        if kwargs.get("group") == "skein.drivers":
            return [SimpleNamespace(name="installed", load=lambda: Installed)]
        return real(**kwargs)

    monkeypatch.setattr("skein.registry.discover.entry_points", fake_entry_points)
    assert main(["list", "drivers", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [(d["name"], d["capabilities"], d["source"]) for d in data] == [
        ("installed", ["read"], "installed")
    ]
