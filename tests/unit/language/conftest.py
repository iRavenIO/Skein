import pytest

from skein.language.keywords import KeywordTable

KEYWORDS: KeywordTable = {
    "When": "start",
    "Then": "task",
    "Wait": "wait",
    "Watch": "watch",
    "Go to:": "scenario",
    "Run": "scenario",
    "Each": "scenario",
    "Return": "scenario",
    "Fail with": "scenario",
}


@pytest.fixture
def keywords() -> KeywordTable:
    return dict(KEYWORDS)
