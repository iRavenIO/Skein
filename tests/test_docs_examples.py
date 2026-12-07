"""The code examples in the docs parse: every gherkin block, and the skein.toml of docs/11."""

import re
from pathlib import Path

import pytest

from skein.env.config import load_config
from skein.language.parser import parse
from skein.registry import Registry

ROOT = Path(__file__).resolve().parents[1]
DOCS = [*sorted((ROOT / "docs").glob("*.md")), ROOT / "README.md"]


def blocks(path: Path, language: str) -> list[str]:
    return re.findall(rf"^```{language}\n(.*?)^```$", path.read_text(), re.MULTILINE | re.DOTALL)


GHERKIN = [
    pytest.param(block, id=f"{path.name}-{number}")
    for path in DOCS
    for number, block in enumerate(blocks(path, "gherkin"), 1)
]


def test_the_docs_have_gherkin_examples() -> None:
    assert len(GHERKIN) >= 3


@pytest.mark.parametrize("block", GHERKIN)
def test_every_gherkin_block_parses(block: str, tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("")
    table = Registry(load_config(tmp_path), tmp_path).keyword_table()
    feature, problems = parse(block, table, "example.feature")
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
