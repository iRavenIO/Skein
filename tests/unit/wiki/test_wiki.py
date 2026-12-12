"""T12.10: skein docs writes wiki pages from the code, and --check compares them."""

import re
import shutil
from pathlib import Path

import pytest

from skein.cli import main
from skein.wiki import DocsError, build_pages, check_pages, write_pages

ROOT = Path(__file__).parents[3]
SAMPLE = ROOT / "examples/skein_sample"
GOOD = ROOT / "tests/unit/lint/packages/good"
EXPECTED = Path(__file__).parent / "expected"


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
    assert "Install: `pip install lintdemo`" in page and "interface 0" in page


def test_a_step_page_has_the_pattern_parameters_and_examples() -> None:
    page = build_pages([GOOD])["step-read_note.md"]
    assert "`THEN read the note {key}`" in page
    assert "| `key` | str | the name of the note |" in page
    assert "- `notes`: `read`" in page and "Safe: yes" in page
    assert "```gherkin\nTHEN read the note a\n```" in page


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


def test_an_extra_file_is_appended_under_notes(tmp_path: Path) -> None:
    pages = build_pages([GOOD])
    out = tmp_path / "wiki"
    out.mkdir()
    (out / "driver-notes.extra.md").write_text("Use it for small notes.\n")
    write_pages(pages, out)
    page = (out / "driver-notes.md").read_text()
    assert page.startswith(pages["driver-notes.md"].rstrip("\n"))
    assert page.endswith("\n## Notes\n\nUse it for small notes.\n")
    assert check_pages(pages, out) == []  # the extra file is not an extra page


def test_two_packages_share_one_home() -> None:
    pages = build_pages([SAMPLE, GOOD])
    assert pages["Home.md"].startswith("# lintdemo, skein-sample wiki")
    assert "driver-notes.md" in pages and "driver-gitlab.md" in pages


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


def test_a_driver_page_lists_the_features_of_each_implementation() -> None:
    page = build_pages([GOOD])["driver-notes.md"]
    implementation = page.split("### `LocalNotes`", 1)[1]
    assert "Features: `tags`" in implementation
    assert "Features this contract knows: `search`, `tags`" in page
