"""The pages follow the design: the logo, the order of the README, the marks of the blocks and the
diagrams (docs/design-use.md of the workspace)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT.parent / "design/iraven/logo"
README = (ROOT / "README.md").read_text(encoding="utf-8")
RAW = "https://raw.githubusercontent.com/iRavenIO/Skein/main/docs/logo/"
LOGO = """\
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/skein-white.svg">
  <img src="docs/logo/skein-ink.svg" alt="Skein" width="168">
</picture>
"""
# The files of the design. A copy that was changed or drawn again has another sum.
SUMS = {
    "skein-ink.svg": "6302ff295dc537a161a6198c22f0027fcbbaf45666ce5cbd3a788e5410e3f644",
    "skein-white.svg": "9738800e6fee06120d1aadff1bdc89f7635964e6c5f6879139b79d5260f8e41e",
}


@pytest.mark.parametrize("name", SUMS)
def test_the_logo_is_the_file_of_the_design(name: str) -> None:
    ours = (ROOT / "docs/logo" / name).read_bytes()
    assert hashlib.sha256(ours).hexdigest() == SUMS[name]
    if DESIGN.is_dir():  # the workspace is there
        assert ours == (DESIGN / name).read_bytes()


def test_the_readme_has_the_logo_a_sentence_the_flow_and_its_output_first() -> None:
    logo = LOGO.replace("docs/logo/", RAW)  # the page is on PyPI too
    assert README.startswith(logo)
    parts = README.removeprefix(logo).split("```")
    title, sentence = parts[0].strip().split("\n\n")
    assert title == "# Skein"
    assert sentence.count(".") == 1 and sentence.endswith(".")
    assert parts[1].startswith("skein\nFLOW:")
    assert not parts[2].strip(), "words between the flow and its output"
    assert parts[3].startswith("text\n$ skein run ")


def test_the_readme_of_a_package_has_the_same_order() -> None:
    folder = ROOT / "examples/skein_sample"
    text = (folder / "README.md").read_text(encoding="utf-8")
    logo = LOGO.replace("docs/logo/", "../../docs/logo/")
    assert text.startswith(logo)
    parts = text.removeprefix(logo).split("```")
    title, sentence = parts[0].strip().split("\n\n")
    assert title.startswith("# ") and sentence.count(".") == 1 and sentence.endswith(".")
    assert parts[1].startswith("skein\nFLOW:")
    assert not parts[2].strip(), "words between the flow and its output"
    command = parts[3].split("\n")[1]
    assert command.startswith("$ skein run flows/")
    assert parts[1] == "skein\n" + (folder / command.split()[3]).read_text(encoding="utf-8")


def test_the_readme_of_a_folder_has_no_logo() -> None:
    folders = ("docs", "examples", "scripts", "src", "tests")
    pages = [page for folder in folders for page in (ROOT / folder).rglob("*.md")]
    found = [page for page in pages if "<picture>" in page.read_text(encoding="utf-8")]
    assert found == [ROOT / "examples/skein_sample/README.md"]


# The only two looks of a node in a diagram; GitHub draws the others.
CLASSES = {
    "main": "classDef main fill:#FF8A5C,stroke:#C4481A,color:#0C2029,stroke-width:2px",
    "part": "classDef part stroke:#137D75,stroke-width:2px",
}
FOLDERS = ("docs", "examples", "scripts", "src", "tests")
PAGES = [
    *sorted(ROOT.glob("*.md")),
    *sorted(page for folder in FOLDERS for page in (ROOT / folder).rglob("*.md")),
]


def diagrams(text: str) -> list[str]:
    return re.findall(r"^ *```mermaid\n(.*?)^ *```$", text, re.MULTILINE | re.DOTALL)


def faults(diagram: str) -> list[str]:
    """What a diagram has that the design does not allow."""
    lines = [line.strip() for line in diagram.splitlines()]
    looks = [line for line in lines if line.startswith("classDef ")]
    found = [f"another look: {line}" for line in looks if line not in CLASSES.values()]
    if lines[len(lines) - len(looks) :] != looks:
        found.append("the looks do not stand at the end")
    rest = [line for line in lines if line not in looks]
    for line in rest:
        if line.startswith(("%%{", "style ", "linkStyle ")) or re.search(
            r"#[0-9a-fA-F]{3,6}\b", line
        ):
            found.append(f"a look of its own: {line}")
    nodes: dict[str, list[str]] = {}
    for line in rest:
        if named := re.fullmatch(r"class ([\w,]+) (\w+)", line):
            nodes.setdefault(named[2], []).extend(named[1].split(","))
        for node, name in re.findall(r"(\w+)[^\s:]*:::(\w+)", line):
            nodes.setdefault(name, []).append(node)
    if set(nodes) != {line.split()[1] for line in looks}:
        found.append(f"used {sorted(nodes)}, but the looks are {looks}")
    if len(nodes.get("main", [])) > 1:
        found.append("more than one main")
    return found


@pytest.mark.parametrize(
    ("diagram", "fault"),
    [
        ("A --> B\nclass A main", "used"),
        (f"A --> B\n{CLASSES['main']}", "used"),
        (f"A --> B\nclass A,B main\n{CLASSES['main']}", "more than one main"),
        (f"A --> B\n{CLASSES['part']}\nclass A part", "at the end"),
        ("A --> B\nclass A warm\nclassDef warm stroke-width:4px", "another look"),
        ("%%{init: {}}%%\nA --> B", "a look of its own"),
        ("A --> B\nstyle A stroke-width:4px", "a look of its own"),
    ],
)
def test_a_diagram_with_another_look_is_found(diagram: str, fault: str) -> None:
    assert any(fault in found for found in faults(diagram)), faults(diagram)


def test_every_diagram_has_only_the_looks_of_the_design() -> None:
    drawn = [(page, text) for page in PAGES for text in diagrams(page.read_text(encoding="utf-8"))]
    assert len(drawn) >= 26
    assert {str(page.relative_to(ROOT)): faults(text) for page, text in drawn if faults(text)} == {}


@pytest.mark.parametrize(
    ("page", "name", "node"),
    [
        ("README.md", "main", 'E["Engine'),
        ("docs/06-kinds.md", "main", 'K["WaitKind'),
        ("docs/16-placement.md", "main", 'P{"Planner'),
        ("docs/17-settings-and-services.md", "part", 'E["Engine'),
        ("docs/19-large-sources.md", "part", 'I["IndexRows'),
    ],
)
def test_the_node_that_a_diagram_is_about_stands_out(page: str, name: str, node: str) -> None:
    first = diagrams((ROOT / page).read_text(encoding="utf-8"))[0]
    assert node in first
    assert f"class {node[0]} {name}\n" in first and CLASSES[name] in first
