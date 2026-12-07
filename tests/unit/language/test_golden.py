import json
from pathlib import Path

import pytest

from skein.language.keywords import KeywordTable
from skein.language.parser import parse
from skein.model.feature import Feature
from skein.model.serialize import from_json, to_json

FIXTURES = Path(__file__).parent / "fixtures"
FEATURES = ["route-new-mr", "readiness"]


@pytest.mark.parametrize("name", FEATURES)
def test_documented_feature_matches_its_golden_model(name: str, keywords: KeywordTable) -> None:
    text = (FIXTURES / f"{name}.feature").read_text()
    feature, problems = parse(text, keywords, f"{name}.feature")
    assert problems == []
    assert feature is not None
    golden = json.loads((FIXTURES / f"{name}.json").read_text())
    assert to_json(feature) == golden
    assert from_json(Feature, golden) == feature


def test_fixtures_are_the_examples_of_docs_04() -> None:
    doc = (Path(__file__).parents[3] / "docs" / "04-feature-language.md").read_text()
    for name in FEATURES:
        assert "```gherkin\n" + (FIXTURES / f"{name}.feature").read_text() + "```" in doc
