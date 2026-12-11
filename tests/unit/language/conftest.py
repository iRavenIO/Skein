import pytest

from skein.language.keywords import KeywordTable

KEYWORDS: KeywordTable = {
    "START": "start",
    "GIVEN": "task",
    "WHEN": "task",
    "THEN": "task",
    "WAIT": "wait",
    "WATCH": "watch",
    "RUN": "scenario",
    "GO": "scenario",
    "RETURN": "scenario",
    "FAIL": "scenario",
}


@pytest.fixture
def keywords() -> KeywordTable:
    return dict(KEYWORDS)
