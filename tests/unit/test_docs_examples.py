"""Every gherkin example of docs/ parses with the parser of 0.2.1 (T13.14).

A block that shows a problem on purpose starts with `# invalid` and is skipped; a template
with <placeholders> (docs/20 · Structure) is not an example. A fragment (lines of a scenario,
or a scenario) is parsed under a feature, as tests/test_docs_examples.py does.
"""

import re
from pathlib import Path

import pytest

from skein.language.parser import parse
from tests.test_docs_examples import whole
from tests.unit.language.conftest import KEYWORDS

DOCS = Path(__file__).resolve().parents[2] / "docs"


def examples() -> list[object]:
    found: list[object] = []
    for path in sorted(DOCS.glob("*.md")):
        if path.name == "DECISIONS.md":
            continue
        text = path.read_text()
        for number, block in enumerate(
            re.findall(r"^```gherkin\n(.*?)^```$", text, re.M | re.S), 1
        ):
            if block.lstrip().startswith("# invalid") or whole(block) is None:
                continue
            found.append(pytest.param(block, id=f"{path.name}-{number}"))
    return found


def test_the_docs_have_examples_in_the_language_of_0_2_1() -> None:
    blocks = examples()
    assert len(blocks) >= 10
    assert any("SCENARIO OUTLINE" in str(getattr(b, "values", [""])[0]) for b in blocks)


@pytest.mark.parametrize("block", examples())
def test_every_example_parses(block: str) -> None:
    feature, problems = parse(whole(block) or "", KEYWORDS, "example.feature")
    assert feature is not None
    assert [(p.code, p.message) for p in problems] == []
