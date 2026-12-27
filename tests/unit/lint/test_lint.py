"""skein lint, one small package per rule."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from skein.cli import main
from skein.lint import lint, lint_folder
from skein.wiki import build_pages

PACKAGES = Path(__file__).parent / "packages"
RULES = sorted(p.name for p in PACKAGES.iterdir() if p.name.startswith("l"))
SAMPLE = Path(__file__).parents[3] / "examples/skein_sample"


def test_there_is_a_package_for_every_rule() -> None:
    wanted = [
        *(f"l00{n}" for n in range(1, 6)),
        *(f"l01{n}" for n in range(7)),
        *(f"l02{n}" for n in range(9)),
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
    assert found.hint is not None and "SKEIN_INTERFACE = 1" in found.hint


def test_a_package_of_interface_0_is_told_what_to_change(tmp_path: Path) -> None:
    folder = _library(tmp_path, LIBRARY)
    init = folder / "src/shareddemo/__init__.py"
    init.write_text(init.read_text().replace("SKEIN_INTERFACE = 1", "SKEIN_INTERFACE = 0"))
    [found] = lint_folder(folder)
    assert found.code == "L001" and "SKEIN_INTERFACE is 0" in found.message
    assert found.hint is not None
    for part in ("SKEIN_INTERFACE = 1", '"skein-core>=0.9,<2"', "docs/18"):
        assert part in found.hint


@pytest.mark.parametrize(
    ("spec", "fits"),
    [
        (">=0.9,<2", True),
        (">=0.9.1,<1", True),
        (">= 1.2 , < 2.0", True),
        (">=0.8,<2", False),
        (">=0.9", False),
        (">=0.9,<3", False),
        ("<2", False),
        (">=0.9,<x", False),
    ],
)
def test_the_versions_of_the_core_that_a_package_takes(
    tmp_path: Path, spec: str, fits: bool
) -> None:
    folder = _library(tmp_path, LIBRARY)
    toml = folder / "pyproject.toml"
    toml.write_text(toml.read_text().replace("skein-core>=0.9,<2", f"skein-core{spec}"))
    assert [p.code for p in lint_folder(folder)] == ([] if fits else ["L004"])


def test_the_version_of_a_package_is_its_own(tmp_path: Path) -> None:
    """The interface is one number, the version another: 0.4.0 and 3.0.0 can both be of 1."""
    folder = _library(tmp_path, LIBRARY)
    for path in (folder / "pyproject.toml", folder / "src/shareddemo/__init__.py"):
        path.write_text(path.read_text().replace('"0.1.0"', '"3.0.0"'))
    assert lint_folder(folder) == []


def test_packages_with_the_same_module_names_lint_in_one_call() -> None:
    results = lint([PACKAGES / "good", PACKAGES / "l001", PACKAGES / "good"])
    assert len(results) == 2  # the same folder twice is one key
    assert results[str(PACKAGES / "l001")][0].code == "L001"
    assert results[str(PACKAGES / "good")] == []


def test_the_sample_package_passes() -> None:
    assert lint_folder(SAMPLE) == []


def test_a_step_with_a_using_sentence_passes(tmp_path: Path) -> None:
    """Its drivers have names of their own, which are no installed contract."""
    package = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", package, ignore=shutil.ignore_patterns("__pycache__"))
    step = package / "src/lintdemo/steps/read_note.py"
    drivers = 'drivers={"first": ["read"], "second": ["read"]},\n    using="[first] or [second]",'
    text = step.read_text().replace('drivers={"notes": ["read"]},', drivers)
    step.write_text(text.replace("ctx.drivers.notes", "ctx.drivers.first"))
    assert "using=" in step.read_text()
    assert lint_folder(package) == []
    page = build_pages([package])["step-read_note.md"]
    assert "`WITH [first] or [second]`" in page and "Safe: yes" in page
    step.write_text(step.read_text().replace('"second": ["read"]', '"second": ["write"]'))
    assert {p.code for p in lint_folder(package)} == {"L015"}


def test_a_step_with_a_natural_key(tmp_path: Path) -> None:
    """`once` is on the wiki page; a name that is no parameter is a problem."""
    package = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", package, ignore=shutil.ignore_patterns("__pycache__"))
    step = package / "src/lintdemo/steps/read_note.py"
    text = step.read_text()
    (name,) = re.findall(r"{(\w+)}", text.split("drivers=")[0])[:1]
    drivers = 'drivers={"notes": ["read"]},'
    step.write_text(text.replace(drivers, f'{drivers}\n    once="{{{name}}}",'))
    assert lint_folder(package) == []
    page = build_pages([package])["step-read_note.md"]
    assert f"Key of a bare `ONCE`: `{{{name}}}`" in page
    step.write_text(text.replace(drivers, f'{drivers}\n    once="{{nothing}}",'))
    found = lint_folder(package)
    assert any("once names nothing" in p.message for p in found), found


def test_a_package_that_cannot_be_imported_is_a_problem_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["skein-core>=0.1,<1"]\n'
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
    err = capsys.readouterr().err
    assert "L005 README.md does not link to the wiki pages" in err
    assert "README.md:1: L005" in err


@pytest.mark.parametrize("command", ["lint", "docs"])
def test_a_readme_next_to_the_packages_is_left_out(command: str, tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# packages\n", encoding="utf-8")
    more = ["--out", str(tmp_path / "wiki")] if command == "docs" else []
    assert main([command, str(tmp_path / "README.md"), str(PACKAGES / "good"), *more]) == 0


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


def test_l024_uses_the_samples_of_the_fixture(tmp_path: Path) -> None:
    package = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", package, ignore=shutil.ignore_patterns("__pycache__"))
    contract = package / "src/lintdemo/contract.py"
    check = (
        "    def precheck(self, capability, params):\n"
        '        if params["key"] != "a/b":\n'
        '            raise ValueError("not a key")\n\n'
    )
    marker = "    @capability(read_only=True)\n"
    contract.write_text(contract.read_text().replace(marker, check + marker))
    [found] = lint_folder(package)
    assert found.code == "L024" and "not a key" in found.message
    assert found.hint is not None and "samples" in found.hint
    fixture = package / "fixtures/notes.yaml"
    fixture.write_text("answers:\n  read: hello\nsamples:\n  read: {key: a/b}\n")
    assert lint_folder(package) == []


def _large(tmp_path: Path, count: int, undocumented: bool = False) -> Path:
    """The good package with a contract of `count` more capabilities, as a generated driver."""
    package = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", package, ignore=shutil.ignore_patterns("__pycache__"))
    doc = "" if undocumented else '        """Do one thing."""\n'
    contract = "".join(
        f"\n    @capability()\n    def call_{n}(self, key: str, page: int = 1) -> str:\n{doc}"
        "        raise NotImplementedError\n"
        for n in range(count)
    )
    local = "".join(
        f"\n    def call_{n}(self, key: str, page: int = 1) -> str:\n        return key\n"
        for n in range(count)
    )
    for name, more in (("contract.py", contract), ("local.py", local)):
        path = package / "src/lintdemo" / name
        path.write_text(path.read_text() + more)
    answers = "".join(f"  call_{n}: {{$sequence: [one, two]}}\n" for n in range(count))
    fixture = package / "fixtures/notes.yaml"
    fixture.write_text(fixture.read_text() + answers)
    return package


def test_a_contract_with_two_thousand_capabilities(tmp_path: Path) -> None:
    """No rule does work for the whole contract again for each capability: that takes minutes,
    and the lint process ends with L003 after 120 s."""
    assert lint_folder(_large(tmp_path, 2000)) == []


def test_a_large_contract_with_a_fault_in_every_capability(tmp_path: Path) -> None:
    found = lint_folder(_large(tmp_path, 2000, undocumented=True))
    assert {p.code for p in found} == {"L020"} and len(found) == 2000
    assert {p.location.line for p in found if p.location} == {6}


@pytest.mark.parametrize("answer", ["{$sequence: [hello, 5]}", "{$sequence: [5, hello]}"])
def test_l024_asks_the_first_answer_of_a_sequence(tmp_path: Path, answer: str) -> None:
    package = _large(tmp_path, 1)
    fixture = package / "fixtures/notes.yaml"
    fixture.write_text(fixture.read_text().replace("read: hello", f"read: {answer}"))
    found = lint_folder(package)
    assert [p.code for p in found] == ([] if answer.endswith("5]}") else ["L024"])


@pytest.mark.parametrize("kind", ["object", "list[object]", "Folder"])
def test_l013_accepts_every_output_type_of_the_docs(tmp_path: Path, kind: str) -> None:
    """`object` is any JSON value, and `Folder` is in the list of docs/05 too."""
    package = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", package, ignore=shutil.ignore_patterns("__pycache__"))
    step = package / "src/lintdemo/steps/read_note.py"
    text = step.read_text().replace('outputs={"text": str}', f'outputs={{"text": {kind}}}')
    step.write_text(text.replace("import Result, then", "import Folder, Result, then"))
    assert lint_folder(package) == []


def test_l013_names_object_in_its_hint() -> None:
    [found] = lint_folder(PACKAGES / "l013")
    assert found.hint is not None and "object" in found.hint and "Folder" in found.hint


def _implements(tmp_path: Path, entry: str) -> Path:
    """A package that registers the contract of another package and extends its class."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "remote"\nversion = "0.1.0"\ndependencies = ["skein-core>=0.5.0,<1"]\n'
        f'[project.entry-points."skein.drivers"]\nremote = "{entry}"\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["src/remotedemo"]\n',
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# remote\n", encoding="utf-8")
    top = tmp_path / "src/remotedemo"
    top.mkdir(parents=True)
    (top / "__init__.py").write_text(
        "from skein_sample.drivers import Chat\n\n"
        'SKEIN_INTERFACE = 1\n__version__ = "0.1.0"\n\n\n'
        "class RemoteChat(Chat):\n"
        '    """A chat service somewhere else."""\n',
        encoding="utf-8",
    )
    return tmp_path


def test_the_package_of_a_contract_from_elsewhere_is_its_own_folder(tmp_path: Path) -> None:
    from skein.registry.package import implementations, load_package

    package = load_package(_implements(tmp_path, "skein_sample.drivers:Chat"))
    assert package.top == "remotedemo" and package.init_file.is_file()
    assert "RemoteChat" in [cls.__name__ for cls in implementations(package)]


def test_a_driver_may_import_the_package_whose_contract_it_implements(tmp_path: Path) -> None:
    assert "L025" not in {
        p.code for p in lint_folder(_implements(tmp_path, "skein_sample.drivers:Chat"))
    }
    assert "L002" not in {p.code for p in lint_folder(tmp_path)}


def _library(folder: Path, mark: str, entries: str = "") -> Path:
    """A package with shared code for drivers and no entry point of its own."""
    (folder / "pyproject.toml").write_text(
        '[project]\nname = "shared"\nversion = "0.1.0"\ndependencies = ["skein-core>=0.9,<2"]\n'
        f'{entries}[tool.hatch.build.targets.wheel]\npackages = ["src/shareddemo"]\n{mark}',
        encoding="utf-8",
    )
    (folder / "README.md").write_text("[Home](../../wiki/Home.md)\n", encoding="utf-8")
    top = folder / "src/shareddemo"
    top.mkdir(parents=True)
    text = 'SKEIN_INTERFACE = 1\n__version__ = "0.1.0"\n'
    (top / "__init__.py").write_text(text, encoding="utf-8")
    return folder


LIBRARY = "[tool.skein]\nlibrary = true\n"


def test_a_library_registers_nothing(tmp_path: Path) -> None:
    assert lint_folder(_library(tmp_path, LIBRARY)) == []


@pytest.mark.parametrize("mark", ["", "[tool.skein]\nlibrary = false\n"])
def test_a_package_without_the_mark_must_register_something(mark: str, tmp_path: Path) -> None:
    [found] = lint_folder(_library(tmp_path, mark))
    assert found.code == "L003" and "registers no entry point" in found.message
    assert found.hint is not None and "library = true" in found.hint


def test_the_other_package_rules_hold_for_a_library(tmp_path: Path) -> None:
    package = _library(tmp_path, LIBRARY)
    (package / "README.md").unlink()
    (package / "src/shareddemo/__init__.py").write_text("", encoding="utf-8")
    toml = package / "pyproject.toml"
    toml.write_text(toml.read_text().replace(",<2", ""), encoding="utf-8")
    assert {p.code for p in lint_folder(package)} == {"L001", "L002", "L004", "L005"}


def test_a_library_that_cannot_be_imported_is_a_problem(tmp_path: Path) -> None:
    package = _library(tmp_path, LIBRARY)
    init = package / "src/shareddemo/__init__.py"
    init.write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    assert "L003" in {p.code for p in lint_folder(package)}


def test_a_library_with_an_entry_point_is_a_contradiction(tmp_path: Path) -> None:
    entries = '[project.entry-points."skein.steps"]\nx = "shareddemo"\n'
    found = [p for p in lint_folder(_library(tmp_path, LIBRARY, entries)) if p.code == "L003"]
    assert len(found) == 1 and "says it is a library" in found[0].message


RUNTIME = ("skein.executors", "skein.stores", "skein.tracers", "skein.triggers")


def _registers(folder: Path, entries: dict[str, str]) -> Path:
    """The package of `_library` with a class `Thing`, and entry points instead of the mark."""
    text = "".join(
        f'[project.entry-points."{group}"]\nthing = "{value}"\n' for group, value in entries.items()
    )
    package = _library(folder, "", text)
    init = package / "src/shareddemo/__init__.py"
    init.write_text(
        init.read_text() + '\n\nclass Thing:\n    """A thing."""\n\n\nlist_of = [1]\n',
        encoding="utf-8",
    )
    return package


@pytest.mark.parametrize("group", RUNTIME)
def test_an_executor_store_tracer_or_trigger_counts(group: str, tmp_path: Path) -> None:
    assert lint_folder(_registers(tmp_path, {group: "shareddemo:Thing"})) == []


def test_a_package_may_register_in_several_groups(tmp_path: Path) -> None:
    entries = {"skein.executors": "shareddemo:Thing", "skein.triggers": "shareddemo:Thing"}
    assert lint_folder(_registers(tmp_path, entries)) == []


@pytest.mark.parametrize("group", RUNTIME)
@pytest.mark.parametrize(
    "value", ["shareddemo:Missing", "shareddemo.nothing:Thing", "shareddemo", "shareddemo:list_of"]
)
def test_each_of_them_is_loaded(group: str, value: str, tmp_path: Path) -> None:
    [found] = lint_folder(_registers(tmp_path, {group: value}))
    assert found.code == "L003" and f"the {group} entry point 'thing'" in found.message


def test_one_wrong_entry_point_beside_a_right_one(tmp_path: Path) -> None:
    entries = {"skein.executors": "shareddemo:Thing", "skein.triggers": "shareddemo:Missing"}
    [found] = lint_folder(_registers(tmp_path, entries))
    assert found.code == "L003" and "skein.triggers" in found.message


def test_the_other_package_rules_hold_for_an_executor(tmp_path: Path) -> None:
    package = _registers(tmp_path, {"skein.executors": "shareddemo:Thing"})
    (package / "README.md").unlink()
    assert {p.code for p in lint_folder(package)} == {"L005"}


def test_a_group_the_core_does_not_have_does_not_count(tmp_path: Path) -> None:
    package = _registers(tmp_path, {"skein.executor": "shareddemo:Thing"})
    [found] = lint_folder(package)
    assert found.code == "L003" and "skein.executors" in found.message


def test_a_package_that_prints_on_import_is_still_linted(tmp_path: Path) -> None:
    folder = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", folder)
    init = next(folder.glob("src/*/__init__.py"))
    init.write_text(init.read_text() + '\nprint("loaded")\n')
    assert lint_folder(folder) == []


def test_l004_reads_a_requirement_with_extras(tmp_path: Path) -> None:
    folder = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", folder)
    toml = folder / "pyproject.toml"
    text = toml.read_text()
    assert '"skein-core>=' in text
    toml.write_text(text.replace('"skein-core>=', '"skein-core[dev]>='))
    assert lint_folder(folder) == []


@pytest.mark.parametrize(
    "fixture",
    [b"answers:\n  read: \xff\n", b"answers:\n  1: x\n", b"answers:\n  1: x\n  zz: y\n"],
    ids=["not-utf8", "a-number-as-name", "names-of-two-types"],
)
def test_a_broken_fixture_is_one_problem_of_its_rule(tmp_path: Path, fixture: bytes) -> None:
    folder = tmp_path / "good"
    shutil.copytree(PACKAGES / "good", folder)
    next(folder.glob("fixtures/*.yaml")).write_bytes(fixture)
    (folder / "README.md").unlink()  # another problem, which must still be told
    found = [p.code for p in lint_folder(folder)]
    assert found.count("L023") == 1 and len(found) == 2 and not {"L003", "L024"} & set(found)
