"""The code examples in the docs parse: every gherkin block, and the skein.toml of docs/11."""

import re
import shutil
from pathlib import Path

import pytest

from skein.env.config import load_config
from skein.language.parser import parse
from skein.registry import Registry

ROOT = Path(__file__).resolve().parents[1]
DOCS = [*sorted((ROOT / "docs").glob("*.md")), ROOT / "README.md"]


def blocks(path: Path, language: str) -> list[str]:
    return re.findall(rf"^```{language}\n(.*?)^```$", path.read_text(), re.MULTILINE | re.DOTALL)


def whole(block: str) -> str | None:
    """The block as a feature file: a fragment (lines of a scenario, or a scenario) is put
    under a feature; a template with <placeholders> is not an example, so it gives None."""
    if re.search(r"<\w", block):
        return None
    first = next(line for line in block.splitlines() if line.strip())
    if first.startswith(("FEATURE:", "@", "#")):
        return block
    indent = len(first) - len(first.lstrip())
    return "FEATURE: Example\n" + ("  SCENARIO: Example\n" if indent >= 4 else "") + block


GHERKIN = [
    pytest.param(block, id=f"{path.name}-{number}")
    for path in DOCS
    for number, block in enumerate(blocks(path, "gherkin"), 1)
    if whole(block) is not None
]


def test_the_docs_have_gherkin_examples() -> None:
    assert len(GHERKIN) >= 3


@pytest.mark.parametrize("block", GHERKIN)
def test_every_gherkin_block_parses(block: str, tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("")
    table = Registry(load_config(tmp_path), tmp_path).keyword_table()
    feature, problems = parse(whole(block) or "", table, "example.feature")
    assert feature is not None
    assert problems == []


def test_the_skein_toml_of_docs_11_loads(tmp_path: Path) -> None:
    (block,) = blocks(ROOT / "docs/11-config-cli-api.md", "toml")[:1]
    (tmp_path / "skein.toml").write_text(block)
    config = load_config(tmp_path)
    assert config.problems == ()
    assert config.wait == "block"
    assert set(config.drivers) == {"gitlab", "model", "chat"}
    assert config.config["owners"]["lead"] == "lead-reviewer"


SAMPLE = ROOT / "examples/skein_sample"
QUICKSTART = ROOT / "examples/quickstart"
# The examples of docs/20 show the language with steps no project has; they are parsed above
# but not planned (the sample project has no step "the documents in {input.docs}").
PLANNED = [block for block in GHERKIN if not str(block.id).startswith("20-")]
# An example that uses the steps of the quickstart project, not those of the sample: the
# README quickstart's `greet` line. It is planned there instead.
USES_QUICKSTART = "THEN greet {input.name}"
# The examples of docs/19 use the large-source steps of skein-steps. They are planned
# against the sample with the test steps of tests/support/rows.py, which stand in for them.
USES_LARGE_SOURCES = ("IN BATCHES OF", "IN CHUNKS OF")


def plan_problems(block: str, tmp_path: Path) -> list[str]:
    from skein import Skein

    if any(marker in block for marker in USES_LARGE_SOURCES):
        from tests.support.rows import large_project

        root = large_project(tmp_path)
    else:
        source = QUICKSTART if USES_QUICKSTART in block else SAMPLE
        shutil.copytree(
            source, tmp_path / "sample", ignore=shutil.ignore_patterns("__pycache__", "tests")
        )
        root = tmp_path / "sample"
    path = root / "features/example.feature"
    path.write_text(block)
    inputs = {"repo": "pet-shop", "mr_iid": 42, "event": "merge_request_event", "project": "x"}
    inputs["name"] = "Ada"
    inputs["video"] = "data/talk.mp4"
    return [f"{p.code} {p.message}" for p in Skein(root).plan(path, inputs).problems]


@pytest.mark.parametrize("block", PLANNED)
def test_every_gherkin_block_plans_against_the_sample(block: str, tmp_path: Path) -> None:
    assert plan_problems(block, tmp_path) == []
