import json
from pathlib import Path

import pytest

from skein.language.keywords import KeywordTable
from skein.language.parser import parse
from skein.model.feature import Feature
from skein.model.serialize import from_json, to_json

FIXTURES = Path(__file__).parent / "fixtures"
FEATURES = ["route-new-mr", "readiness", "triage"]
# The doc whose example each fixture is: the first two are in docs/04, the complete one in docs/20.
DOCS = {"route-new-mr": "04-feature-language", "readiness": "04-feature-language"}


@pytest.mark.parametrize("name", FEATURES)
def test_documented_feature_matches_its_golden_model(name: str, keywords: KeywordTable) -> None:
    text = (FIXTURES / f"{name}.feature").read_text()
    feature, problems = parse(text, keywords, f"{name}.feature")
    assert problems == []
    assert feature is not None
    golden = json.loads((FIXTURES / f"{name}.json").read_text())
    assert to_json(feature) == golden
    assert from_json(Feature, golden) == feature


def test_fixtures_are_the_examples_of_the_docs() -> None:
    for name in FEATURES:
        doc = DOCS.get(name, "20-language-0.2.1")
        text = (Path(__file__).parents[3] / "docs" / f"{doc}.md").read_text()
        assert "```gherkin\n" + (FIXTURES / f"{name}.feature").read_text() + "```" in text
