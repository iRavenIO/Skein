"""T12.9: skein lint, one small package per rule."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from skein.cli import main
from skein.lint import lint, lint_folder

PACKAGES = Path(__file__).parent / "packages"
RULES = sorted(p.name for p in PACKAGES.iterdir() if p.name.startswith("l"))
SAMPLE = Path(__file__).parents[3] / "examples/skein_sample"


def test_there_is_a_package_for_every_rule() -> None:
    wanted = [
        *(f"l00{n}" for n in range(1, 6)),
        *(f"l01{n}" for n in range(7)),
        *(f"l02{n}" for n in range(8)),
    ]
    assert sorted(wanted) == RULES


def test_the_good_package_breaks_no_rule() -> None:
    assert lint_folder(PACKAGES / "good") == []


@pytest.mark.parametrize("rule", RULES)
def test_each_package_breaks_exactly_its_rule(rule: str) -> None:
    found = lint_folder(PACKAGES / rule)
    assert found, f"{rule} gave no problem"
    assert {p.code for p in found} == {rule.upper()}
    for item in found:
        assert item.message and item.hint and item.location is not None
        assert item.location.line >= 1 and item.location.file


def test_problems_name_the_file_and_the_fix() -> None:
    [found] = lint_folder(PACKAGES / "l001")
    assert found.location is not None and found.location.file.endswith("lintdemo/__init__.py")
    assert found.hint is not None and "SKEIN_INTERFACE = 0" in found.hint


def test_packages_with_the_same_module_names_lint_in_one_call() -> None:
    results = lint([PACKAGES / "good", PACKAGES / "l001", PACKAGES / "good"])
    assert len(results) == 2  # the same folder twice is one key
    assert results[str(PACKAGES / "l001")][0].code == "L001"
    assert results[str(PACKAGES / "good")] == []


def test_the_sample_package_passes() -> None:
    assert lint_folder(SAMPLE) == []


def test_a_package_that_cannot_be_imported_is_a_problem_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["skein>=0.1,<1"]\n'
        '[project.entry-points."skein.steps"]\nx = "brokenpkg.step"\n'
    )
    (tmp_path / "brokenpkg").mkdir()
    (tmp_path / "brokenpkg/__init__.py").write_text("raise RuntimeError('boom')\n")
    codes = {p.code for p in lint_folder(tmp_path)}
    assert "L003" in codes


def test_a_folder_without_pyproject_is_a_problem(tmp_path: Path) -> None:
    [found] = lint_folder(tmp_path)
    assert found.code == "L003" and "pyproject.toml" in found.message


def test_exit_status_0_for_a_clean_package(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["lint", str(PACKAGES / "good")]) == 0
    assert "ok" in capsys.readouterr().out


def test_exit_status_2_and_the_problem_lines(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["lint", str(PACKAGES / "good"), str(PACKAGES / "l005")]) == 2
    out = capsys.readouterr().out
    assert "L005 README.md does not link to the wiki pages" in out
    assert "README.md:1: L005" in out


def test_json_shape(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["lint", "--json", str(PACKAGES / "l004"), str(PACKAGES / "good")]) == 2
    bad, good = json.loads(capsys.readouterr().out)
    assert bad["folder"] == str(PACKAGES / "l004") and good["problems"] == []
    [problem] = bad["problems"]
    assert set(problem) == {"code", "message", "file", "line", "hint"}
    assert problem["code"] == "L004" and problem["file"].endswith("pyproject.toml")


def test_as_a_process() -> None:
    done = subprocess.run(
        [str(Path(sys.executable).parent / "skein"), "lint", str(SAMPLE)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_l012_wants_the_keyword_of_the_decorator_in_capitals() -> None:
    import types

    from skein import given, then
    from skein.lint.steps import l012
    from skein.registry.package import LoadedStep

    @then("read the note {key}", examples=["Then read the note a"])
    def old(ctx: object, key: str) -> None:
        """Read."""

    @given("have the note {key}", examples=["GIVEN have the note a", "THEN have the note b"])
    def new(ctx: object, key: str) -> None:
        """Have."""

    module = types.ModuleType("lint_demo")  # no __file__: the problem names the module
    found = l012(LoadedStep("old", module, old, old.to_def()))
    assert [p.code for p in found] == ["L012"]
    assert found[0].hint is not None and "THEN" in found[0].hint and "capitals" in found[0].hint
    others = l012(LoadedStep("new", module, new, new.to_def()))
    assert [p.code for p in others] == ["L012"]  # the second example names another keyword
    assert "does not start with GIVEN" in others[0].message


def test_l027_wants_a_frozenset_of_text(tmp_path: Path) -> None:
    package = tmp_path / "l027"
    shutil.copytree(PACKAGES / "l027", package, ignore=shutil.ignore_patterns("__pycache__"))
    local = package / "src/lintdemo/local.py"
    text = local.read_text().replace('frozenset({"tags", "colours"})', '["tags"]')
    local.write_text(text)
    [found] = lint_folder(package)
    assert found.code == "L027" and "frozenset" in found.message


def test_l027_names_the_unknown_feature() -> None:
    [found] = lint_folder(PACKAGES / "l027")
    assert "colours" in found.message and "Notes" in found.message
