"""skein docs writes wiki pages from the code, and --check compares them."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from skein.cli import main
from skein.model.definitions import StepDef
from skein.registry.package import load_package
from skein.wiki import DocsError, build_pages, check_pages, home_page, write_pages
from skein.wiki.pages import first_sentence, step_page
from skein.wiki.split import groups

ROOT = Path(__file__).parents[3]
SAMPLE = ROOT / "examples/skein_sample"
GOOD = ROOT / "tests/unit/lint/packages/good"
EXPECTED = Path(__file__).parent / "expected"
# Nothing is on PyPI, so a page installs from the repository, as the READMEs do.
REPOSITORY = "https://github.com/iRavenIO/Skein"


def uv_add(name: str, folder: str) -> str:
    return f'`uv add "{name} @ git+{REPOSITORY}#subdirectory={folder}"`'


INSTALL = "`uv add lintdemo`"


@pytest.fixture(scope="module")
def sample_pages() -> dict[str, str]:
    return build_pages([SAMPLE])


def test_pages_for_the_sample_match_the_snapshots(sample_pages: dict[str, str]) -> None:
    assert sorted(sample_pages) == sorted(p.name for p in EXPECTED.glob("*.md"))
    for name, text in sample_pages.items():
        assert text == (EXPECTED / name).read_text(), name


def test_the_committed_wiki_of_the_sample_is_up_to_date(sample_pages: dict[str, str]) -> None:
    assert check_pages(sample_pages, SAMPLE / "wiki") == []


def test_a_page_for_every_driver_and_step_and_a_home(sample_pages: dict[str, str]) -> None:
    assert {n for n in sample_pages if n.startswith("driver-")} == {
        "driver-chat.md",
        "driver-gitlab.md",
        "driver-model.md",
    }
    assert len([n for n in sample_pages if n.startswith("step-")]) == 17  # 16 + checklist
    assert "Home.md" in sample_pages


def test_home_links_point_at_pages_that_exist(sample_pages: dict[str, str]) -> None:
    links = re.findall(r"\]\(([^)]+)\)", sample_pages["Home.md"])
    assert len(links) == 20  # 19 + checklist
    assert all(link in sample_pages for link in links)
    assert all(f"({name})" in sample_pages["Home.md"] for name in sample_pages if name != "Home.md")


def test_the_output_is_deterministic_and_has_no_local_paths(
    sample_pages: dict[str, str],
) -> None:
    assert build_pages([SAMPLE]) == sample_pages
    text = "\n".join(sample_pages.values())
    assert str(ROOT) not in text and "/Users/" not in text
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", text)


def test_a_driver_page_has_capabilities_settings_and_the_fixture() -> None:
    page = build_pages([GOOD])["driver-notes.md"]
    assert "### `read(key: str) -> str`" in page and "Read a note." in page
    assert "- Flags: read-only" in page and "A step that uses it is safe: yes" in page
    assert 'use = "lintdemo.local:LocalNotes"' in page
    assert '| `root` | str | "." | no | The folder the notes live in. | `root` |' in page
    assert "`SKEIN_DRIVERS__NOTES__ROOT`" in page
    assert "```yaml\nanswers:\n  read: hello\n```" in page
    assert f"Install: {INSTALL}" in page and "interface 1" in page


def test_a_step_page_has_the_pattern_parameters_and_examples() -> None:
    page = build_pages([GOOD])["step-read_note.md"]
    assert "`THEN read the note {key}`" in page
    assert "| `key` | str | the name of the note |" in page
    assert "- `notes`: `read`" in page and "Safe: yes" in page
    assert "```skein\nTHEN read the note a\n```" in page


def copy_of_good(tmp_path: Path) -> Path:
    package = tmp_path / "pkg"
    shutil.copytree(GOOD, package, ignore=shutil.ignore_patterns("__pycache__"))
    return package


def keep_off_pypi(package: Path) -> None:
    project = package / "pyproject.toml"
    text = project.read_text(encoding="utf-8")
    line = 'classifiers = ["Private :: Do Not Upload"]'
    project.write_text(text.replace("[project]", f"[project]\n{line}", 1), encoding="utf-8")


def test_the_install_line_names_the_extra_of_an_implementation(tmp_path: Path) -> None:
    package = copy_of_good(tmp_path)
    project = package / "pyproject.toml"
    project.write_text(
        project.read_text() + "\n[project.optional-dependencies]\nlocal = []\n", encoding="utf-8"
    )
    page = build_pages([package])["driver-notes.md"]
    assert 'Install: `uv add "lintdemo[local]"`' in page
    keep_off_pypi(package)
    page = build_pages([package])["driver-notes.md"]
    # Outside a repository the folder is taken to be `packages/<folder>`.
    assert "Install: " + uv_add("lintdemo[local]", "packages/pkg") in page


def test_the_install_line_is_one_command_and_asks_for_no_clone(tmp_path: Path) -> None:
    package = copy_of_good(tmp_path)
    keep_off_pypi(package)
    page = build_pages([package])["driver-notes.md"]
    assert "Install: " + uv_add("lintdemo", "packages/pkg") in page
    assert "pip install" not in page and "clone" not in page


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True)


@pytest.mark.parametrize(
    "remote",
    [
        "git@example.com:team/kit.git",
        "https://someone:hidden@example.com/team/kit.git",
    ],
)
def test_the_repository_comes_from_git_when_the_project_names_none(
    tmp_path: Path, remote: str
) -> None:
    package = copy_of_good(tmp_path / "packages")
    keep_off_pypi(package)
    project = package / "pyproject.toml"
    project.write_text(re.sub(r"(?m)^\[project.urls\]\nRepository = .*\n", "", project.read_text()))
    git(tmp_path, "init", "-q")
    git(tmp_path, "remote", "add", "origin", remote)
    page = build_pages([package])["driver-notes.md"]
    command = 'uv add "lintdemo @ git+https://example.com/team/kit#subdirectory=packages/pkg"'
    assert command in page and "hidden" not in page


def with_contract(tmp_path: Path, body: str) -> Path:
    package = copy_of_good(tmp_path)
    contract = package / "src/lintdemo/contract.py"
    head = contract.read_text().split("class Notes(Driver):")[0]
    contract.write_text(head + "class Notes(Driver):\n" + body)
    return package


def capability(name: str, doc: str) -> str:
    return (
        "    @capability(read_only=True)\n"
        f"    def {name}(self, key: str) -> str:\n"
        f'        """{doc}"""\n'
        "        raise NotImplementedError\n\n"
    )


FEATURES = '    features = frozenset({"tags", "search"})\n\n'


def test_a_link_of_the_text_that_goes_nowhere_is_dropped(tmp_path: Path) -> None:
    doc = "Read, see [the list](/api/events/) and [the site](https://example.com/a)."
    package = with_contract(tmp_path, '    """Notes."""\n\n' + FEATURES + capability("read", doc))
    page = build_pages([package])["driver-notes.md"]
    assert "Read, see the list and [the site](https://example.com/a)." in page


@pytest.mark.parametrize(
    ("version", "kept"),
    [
        ("19.7", True),
        ("v3", False),
        ("VERSION", False),
        ("version not set", False),
        ("0.0.0+APP-VERSION", False),
        ("1001.0.0-SNAPSHOT-b645a4", False),
    ],
)
def test_only_a_version_that_is_a_number_is_shown(tmp_path: Path, version: str, kept: bool) -> None:
    doc = f'    """Notes API, version {version}."""\n\n'
    pages = build_pages([with_contract(tmp_path, doc + FEATURES + capability("read", "Read."))])
    line = f"Notes API, version {version}." if kept else "Notes API."
    assert f"# Driver `notes`\n\n{line}\n" in pages["driver-notes.md"]
    assert f"(driver-notes.md): {line}\n" in pages["Home.md"]


def links(text: str) -> list[str]:
    return re.findall(r"\]\(([^)#:]+\.md)\)", text)


def test_the_names_of_a_group_may_begin_on_the_next_line() -> None:
    text = "Notes API.\n\n- Old: notes:\n  first,\n  second\n- New: third"
    found, rest = groups(text, ["first", "second", "third"])
    assert found == {"Old: notes": ["first", "second"], "New": ["third"]}
    assert rest == "Notes API."


def test_a_page_that_is_too_long_is_split_by_group(tmp_path: Path) -> None:
    doc = (
        '    """Notes API.\n\n    3 operations, by tag:\n\n'
        '    - Old notes: first,\n      second\n    - Packages: Swift: third\n    """\n\n'
    )
    long = "word " * 50_000
    body = "".join(capability(name, long) for name in ("first", "second", "third"))
    package = with_contract(tmp_path, doc + FEATURES + body + capability("read", "Read."))
    pages = build_pages([package])
    drivers = [name for name in pages if name.startswith("driver-")]
    assert drivers == [
        "driver-notes--fake-script.md",
        "driver-notes--old-notes-2.md",
        "driver-notes--old-notes.md",
        "driver-notes--other.md",
        "driver-notes--packages-swift.md",
        "driver-notes.md",
    ]
    assert all(len(text.encode()) <= 400_000 for text in pages.values())
    index = pages["driver-notes.md"]
    assert sorted(set(links(index))) == drivers[:-1]
    assert "- Old notes: first" not in index and "## Implementations" in index
    assert "- [Packages: Swift](driver-notes--packages-swift.md): `third`\n" in index
    for name in ("first", "second", "third", "read"):
        assert sum(text.count(f"### `{name}(") for text in pages.values()) == 1
    assert all("(driver-notes.md)" in pages[name] for name in drivers[:-1])
    assert links(pages["Home.md"]).count("driver-notes.md") == 1
    assert not any("--" in name for name in links(pages["Home.md"]))


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("Notes kept\n    somewhere. And more.", "Notes kept somewhere."),
        ("Reads v1.2 files, e.g. a list. Then ends.", "Reads v1.2 files, e.g. a list."),
        ("Is it there? It says so.", "Is it there?"),
        ("Without an end\n\nAnother paragraph.", "Without an end"),
        ("Says `a. B` to a person. Ends.", "Says `a. B` to a person."),
        ("", ""),
    ],
)
def test_home_takes_the_first_sentence(text: str, first: str) -> None:
    assert first_sentence(text) == first


def test_home_has_the_whole_sentence_of_a_docstring(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    shutil.copytree(GOOD, package, ignore=shutil.ignore_patterns("__pycache__"))
    contract = package / "src/lintdemo/contract.py"
    old = '"""Notes kept somewhere."""'
    assert old in contract.read_text()
    new = '"""Notes that are kept\n    in one place. A second sentence."""'
    contract.write_text(contract.read_text().replace(old, new))
    home = build_pages([package])["Home.md"]
    assert "- [`notes`](driver-notes.md): Notes that are kept in one place.\n" in home


def test_write_then_check_passes_and_a_changed_docstring_fails(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    shutil.copytree(GOOD, package, ignore=shutil.ignore_patterns("__pycache__"))
    out = tmp_path / "wiki"
    write_pages(build_pages([package]), out)
    assert check_pages(build_pages([package]), out) == []
    contract = package / "src/lintdemo/contract.py"
    contract.write_text(
        contract.read_text().replace('"""Read a note."""', '"""Read a note now."""')
    )
    assert check_pages(build_pages([package]), out) == ["changed: driver-notes.md"]


def test_check_lists_missing_changed_and_extra_pages(tmp_path: Path) -> None:
    pages = build_pages([GOOD])
    out = tmp_path / "wiki"
    write_pages(pages, out)
    (out / "step-read_note.md").unlink()
    (out / "Home.md").write_text("changed\n")
    (out / "step-old.md").write_text("an old page\n")
    assert check_pages(pages, out) == [
        "changed: Home.md",
        "missing: step-read_note.md",
        "extra: step-old.md",
    ]


def test_an_extra_file_stands_under_notes_before_the_first_heading(tmp_path: Path) -> None:
    pages = build_pages([GOOD])
    out = tmp_path / "wiki"
    out.mkdir()
    (out / "driver-notes.extra.md").write_text("Use it for small notes.\n")
    write_pages(pages, out)
    head, rest = pages["driver-notes.md"].split("\n## ", 1)
    page = (out / "driver-notes.md").read_text()
    assert page == f"{head}\n## Notes\n\nUse it for small notes.\n\n## {rest}"
    assert check_pages(pages, out) == []  # the extra file is not an extra page


def test_an_extra_file_with_its_own_heading_gets_no_other(tmp_path: Path) -> None:
    pages = build_pages([GOOD])
    out = tmp_path / "wiki"
    out.mkdir()
    (out / "driver-notes.extra.md").write_text("## How to use\n\nSo.\n")
    write_pages(pages, out)
    page = (out / "driver-notes.md").read_text()
    assert "## Notes" not in page
    assert page.index("## How to use") < page.index("## Capabilities")


def test_a_long_description_comes_after_the_notes(tmp_path: Path) -> None:
    doc = '    """Notes API.\n\n    A long list of names."""\n\n'
    package = with_contract(tmp_path, doc + FEATURES + capability("read", "Read."))
    page = build_pages([package])["driver-notes.md"]
    assert page.index("Package `lintdemo`") < page.index("## About\n\nA long list of names.")


def test_two_packages_share_one_home() -> None:
    pages = build_pages([SAMPLE, GOOD])
    assert pages["Home.md"].startswith("# Packages wiki")
    assert "driver-notes.md" in pages and "driver-gitlab.md" in pages


@pytest.mark.parametrize(
    ("kinds", "title"),
    [
        (["driver", "driver"], "Drivers"),
        (["step"], "Steps"),
        (["driver", "trigger"], "Drivers"),
        (["executor", "store", "trigger"], "Platform packages"),
        (["driver", "step"], "Packages"),
    ],
)
def test_home_of_several_packages_is_named_by_what_they_hold(kinds: list[str], title: str) -> None:
    index = [{"kind": k, "name": "x", "page": "x.md", "line": ""} for k in kinds]
    assert home_page(["one", "two"], index).startswith(f"# {title} wiki\n")
    assert home_page(["one"], index).startswith("# one wiki\n")


def test_two_packages_that_make_the_same_page_are_refused() -> None:
    with pytest.raises(DocsError, match="two packages make the page"):
        build_pages([GOOD, GOOD])


def test_a_package_that_cannot_load_is_refused(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\n'
        '[project.entry-points."skein.steps"]\nx = "nothere.step"\n'
    )
    with pytest.raises(DocsError, match="cannot load"):
        build_pages([tmp_path])


def test_the_command_writes_and_checks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = str(tmp_path / "wiki")
    assert main(["docs", str(GOOD), "--out", out]) == 0
    assert "wrote 3 pages" in capsys.readouterr().out
    assert main(["docs", str(GOOD), "--out", out, "--check"]) == 0
    (tmp_path / "wiki/Home.md").write_text("old\n")
    assert main(["docs", str(GOOD), "--out", out, "--check"]) == 1
    assert capsys.readouterr().out.strip() == "changed: Home.md"


def test_the_command_exits_2_for_a_package_it_cannot_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["docs", str(tmp_path), "--out", str(tmp_path / "w")]) == 2
    assert "cannot" in capsys.readouterr().err


def test_a_step_page_shows_the_rules_of_its_parameters_and_outputs() -> None:
    from types import SimpleNamespace

    from skein.model.definitions import ParamDef, StepDef
    from skein.wiki.pages import step_page

    step = StepDef(
        "pkg:answer",
        "Then",
        "task",
        "answer {issue}",
        description="Answer.",
        name="answer",
        params=(ParamDef("issue", "str", "the issue"),),
        outputs={"status": "str"},
        rules={"issue": "required|text|max:20"},
        output_rules={"status": "required|in:a,b|convert"},
    )
    package = SimpleNamespace(pyproject={"project": {"name": "pkg"}})
    page = step_page(package, step, {})  # type: ignore[arg-type]
    assert "| `issue` | str | the issue | required\\|text\\|max:20 |" in page
    assert "| `status` | str | required\\|in:a,b\\|convert |" in page
    plain = step_page(package, StepDef("pkg:p", "Then", "task", "p", name="p"), {})  # type: ignore[arg-type]
    assert "Rules" not in plain


PLATFORM = '''"""A package for the platform."""

from typing import Any

from skein import Settings, setting

SKEIN_INTERFACE = 1
__version__ = "0.4.0"


class Harbour:
    """Runs each job in a container.

    It needs the command `harbour`.
    """


class Bucket:
    """Keeps the runs in a bucket."""


class Collector:
    """Sends the spans to a collector."""

    class Config(Settings):
        endpoint: str = setting("http://localhost:4318", doc="where the collector listens")
        token: str | None = setting(None, secret=True, doc="the key of the collector")


class Pipeline:
    pass
'''


def _platform(folder: Path) -> Path:
    groups = {
        "executors": 'harbour = "platformdemo:Harbour"',
        "stores": 'bucket = "platformdemo:Bucket"',
        "tracers": 'collector = "platformdemo:Collector"',
        "triggers": 'pipeline = "platformdemo:Pipeline"',
    }
    tables = "".join(
        f'[project.entry-points."skein.{group}"]\n{entry}\n' for group, entry in groups.items()
    )
    (folder / "src/platformdemo").mkdir(parents=True)
    (folder / "src/platformdemo/__init__.py").write_text(PLATFORM)
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "platform-demo"\nversion = "0.4.0"\n{tables}'
    )
    return folder


def test_a_page_for_each_executor_store_tracer_and_trigger(tmp_path: Path) -> None:
    """Each of the other groups of entry points has its pages."""
    package = _platform(tmp_path)
    pages = build_pages([package])
    assert sorted(pages) == [
        "Home.md",
        "executor-harbour.md",
        "store-bucket.md",
        "tracer-collector.md",
        "trigger-pipeline.md",
    ]
    page = pages["executor-harbour.md"]
    assert page.startswith("# Executor `harbour`\n\nRuns each job in a container.\n\nIt needs the")
    assert "Package `platform-demo` · group `skein.executors` · interface 1" in page
    assert '[executors.harbour]\ntype = "harbour"' in page
    assert "Install: `uv add platform-demo`" in page
    keep_off_pypi(package)
    page = build_pages([package])["executor-harbour.md"]
    # No repository is known here, so the command says where it goes.
    folder = f"packages/{tmp_path.name}"
    command = f'uv add "platform-demo @ git+<repository>#subdirectory={folder}"'
    assert f"Install: `{command}`" in page and "Settings" not in page
    assert '[store]\nurl = "bucket://…"' in pages["store-bucket.md"]
    assert "No description." in pages["trigger-pipeline.md"]
    tracer = pages["tracer-collector.md"]
    assert '[tracing]\nuse = "collector"' in tracer
    assert "`SKEIN_SERVICES__TRACING__ENDPOINT`" in tracer
    assert "| `token` | str \\| None | null | yes | the key of the collector |" in tracer


def test_home_lists_them(tmp_path: Path) -> None:
    home = build_pages([_platform(tmp_path)])["Home.md"]
    assert "## Executors\n\n- [`harbour`](executor-harbour.md): Runs each job in" in home
    assert "## Stores\n\n- [`bucket`](store-bucket.md)" in home
    assert "## Tracers\n\n- [`collector`](tracer-collector.md)" in home
    assert "## Triggers\n\n- [`pipeline`](trigger-pipeline.md)\n" in home
    assert "## Drivers" not in home, "a package without steps and drivers has no empty list"
    both = build_pages([tmp_path, GOOD])["Home.md"]
    assert both.index("## Drivers") < both.index("## Task steps") < both.index("## Executors")


def test_a_driver_page_lists_the_features_of_each_implementation() -> None:
    page = build_pages([GOOD])["driver-notes.md"]
    implementation = page.split("### `LocalNotes`", 1)[1]
    assert "Features: `tags`" in implementation
    assert "Features this contract knows: `search`, `tags`" in page


def test_a_package_that_prints_on_import_still_gets_its_pages(tmp_path: Path) -> None:
    folder = copy_of_good(tmp_path)
    init = next(folder.glob("src/*/__init__.py"))
    init.write_text(init.read_text() + '\nprint("loaded")\n')
    assert "Home.md" in build_pages([folder])


def test_an_optional_driver_without_a_contract_is_as_safe_as_in_the_catalog() -> None:
    step = StepDef(
        "s:step", "Then", "task", "step", drivers={"x": ("read",)}, optional_drivers=("x",)
    )
    package = load_package(GOOD)
    assert "Safe: yes" in step_page(package, step, {})
