"""docs/20 is the whole specification of the language: nothing is missing in it, and no other
document names a keyword or a code that does not exist."""

import re
from pathlib import Path

import pytest

from skein.language import keywords
from skein.registry import Registry

ROOT = Path(__file__).resolve().parents[2]
DOCS = sorted((ROOT / "docs").glob("*.md"))
READMES = [
    file
    for folder in ("src", "tests", "examples", "scripts", ".github")
    for file in (ROOT / folder).rglob("README.md")
    if ".venv" not in file.parts and "packages" not in file.parts
]
LINKED = sorted({*DOCS, ROOT / "README.md", *READMES})
REFERENCE = (ROOT / "docs/20-language.md").read_text()
CODE = re.compile(r"\b[SPDRCLK]\d{3}\b")
# Other files beside them are not in git, so a link to one is broken for a reader.
IN_ROOT = {
    "README.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "Makefile",
    "pyproject.toml",
    "skein.toml",
}
REMOVED = {"S033", "P024"}  # the reference says so; DECISIONS.md still names them
FORMS = (
    "{name.output}",
    "{scenario.name.output}",
    "{x}",
    "{x.field}",
    "{input.x}",
    "{config.a.b}",
    "{run.id}",
    "{run.failure.reason}",
    "{ref.output.key}",
    "{ref.output?}",
)


def source_codes() -> set[str]:
    found: set[str] = set()
    for file in (ROOT / "src/skein").rglob("*.py"):
        found |= set(re.findall(r'"([SPDRCLK]\d{3})"', file.read_text()))
    return found


def known_keywords(tmp_path: Path) -> set[str]:
    """Every word of every keyword: of the kinds, of the structure, of the sub-lines, and of
    the shapes a keyword is completed with."""
    from skein.env.config import load_config

    (tmp_path / "skein.toml").write_text("")
    table = Registry(load_config(tmp_path), tmp_path).keyword_table()
    every = [
        *table,
        *keywords.CONTINUATIONS,
        *keywords.CONTROL_KEYWORDS,
        *keywords.STRUCTURE_KEYWORDS,
        *keywords.SOFT_KEYWORDS,
    ]
    completions = {"TIMES", "EVERY", "FAILURES", "AT", "MOST"}
    return {word.strip(":") for keyword in every for word in keyword.split()} | completions


def test_every_keyword_is_in_the_reference(tmp_path: Path) -> None:
    words = set(re.findall(r"\b[A-Z]{2,}\b", REFERENCE))
    assert known_keywords(tmp_path) - words == set()


def test_every_code_is_in_the_table_of_the_reference() -> None:
    codes = REFERENCE[REFERENCE.index("## Problem codes") :]
    assert sorted(source_codes() - set(CODE.findall(codes))) == []


def test_the_reference_has_no_code_that_does_not_exist() -> None:
    assert sorted(set(CODE.findall(REFERENCE)) - source_codes() - REMOVED) == []


@pytest.mark.parametrize("form", FORMS)
def test_every_reference_form_is_in_the_reference(form: str) -> None:
    assert f"`{form}`" in REFERENCE


def tables_and_blocks(text: str) -> str:
    """The code blocks and the table rows of a document."""
    blocks = re.findall(r"^```\w*\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    rows = [line for line in text.splitlines() if line.lstrip().startswith("|")]
    return "\n".join([*blocks, *rows])


@pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)
def test_other_documents_name_only_codes_of_the_reference(path: Path) -> None:
    found = set(CODE.findall(tables_and_blocks(path.read_text())))
    assert sorted(found - set(CODE.findall(REFERENCE))) == []


@pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)
def test_every_keyword_of_an_example_exists(path: Path, tmp_path: Path) -> None:
    """The first word in capitals of each line of a feature example."""
    known = known_keywords(tmp_path)
    for block in re.findall(r"^```skein\n(.*?)^```$", path.read_text(), re.M | re.S):
        found = set(re.findall(r"^ *([A-Z]{2,})\b", block, re.M))
        assert found - known == set()


def test_the_concepts_have_no_syntax_table() -> None:
    """docs/04 explains; the tables of keywords, sub-lines and forms are in docs/20 only."""
    text = (ROOT / "docs/04-flow-language.md").read_text()
    assert re.findall(r"^\|.*\|$\n^\|[-| ]+\|$", text, re.M) == [
        "| Check | Example of a problem |\n|---|---|"
    ]


def anchors(text: str) -> set[str]:
    """The anchors of the headings, as GitHub writes them."""
    found = set()
    for heading in re.findall(r"^#+ (.*)$", text, re.M):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).strip().lower()
        found.add(re.sub(r"[^\w\- ]", "", plain).replace(" ", "-"))
    return found


@pytest.mark.parametrize("path", LINKED, ids=lambda path: str(path.relative_to(ROOT)))
def test_every_link_between_the_documents_works(path: Path) -> None:
    broken = []
    for target, _, anchor in re.findall(r"\]\((?!http)([^)#\s]*)(#([^)\s]+))?\)", path.read_text()):
        file = path.parent / target if target else path
        if (
            not file.exists()
            or (file.is_file() and file.resolve().parent == ROOT and file.name not in IN_ROOT)
            or (anchor and file.suffix == ".md" and anchor not in anchors(file.read_text()))
        ):
            broken.append(f"{target}#{anchor}")
    assert broken == []
