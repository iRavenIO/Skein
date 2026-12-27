"""The names of the core that the Editor reads (`skein_editor.language`). They are not part of
interface 1, so this test is what tells that one of them is gone or has another shape."""

import re

from skein.language import keywords, lexer, parser, references
from skein.planner import dataflow


def test_the_names_that_the_editor_reads_have_the_shape_it_needs() -> None:
    for pattern in (parser._RETRY, keywords._CAP, keywords._COMPARE):
        assert isinstance(pattern, re.Pattern)
    assert re.search(r"\([^()]*\|[^()]*\)", keywords._COMPARE.pattern)  # the operators
    for units in (keywords._UNITS, keywords._SIZE_UNITS):
        assert units and all(isinstance(unit, str) for unit in units)
    for words in (references.RESERVED, dataflow.RUN_FACTS["failure"]):
        assert words and all(isinstance(word, str) for word in words)
    assert isinstance(lexer.DOC_FENCE, str) and lexer.DOC_FENCE
