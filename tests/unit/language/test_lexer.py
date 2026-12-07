from skein.language.errors import SyntaxProblem
from skein.language.lexer import RawLine, lex

FEATURE = """\
# a comment
@needs:network:internal @team
Feature: Route
  Sends each MR.

  Scenario: Main
    # indented comment
    Then judge the fix with the rubric
      \"\"\"
      Pass if every check passes.
        Keep this indent.
      \"\"\"
    Go to: Other
"""


def test_levels_text_and_locations() -> None:
    lines, problems = lex(FEATURE, "f.feature")
    assert problems == []
    assert [(x.indent, x.kind) for x in lines] == [
        (0, "tags"),
        (0, "line"),
        (1, "line"),
        (1, "line"),
        (2, "line"),
        (3, "doc"),
        (2, "line"),
    ]
    assert lines[1].text == "Feature: Route"
    assert lines[4].location.line == 8 and lines[4].location.column == 5
    assert lines[4].location.file == "f.feature"


def test_comments_and_blank_lines_are_dropped() -> None:
    lines, _ = lex("\n# x\n   \nFeature: F\n  # y\n")
    assert [x.text for x in lines] == ["Feature: F"]


def test_tags() -> None:
    lines, _ = lex(FEATURE)
    assert lines[0].tags == ("needs:network:internal", "team")


def test_bad_tag() -> None:
    lines, problems = lex("@ok notatag\nFeature: F\n")
    assert [p.code for p in problems] == ["S004"]
    assert [x.text for x in lines] == ["Feature: F"]


def test_doc_string_keeps_inner_indentation() -> None:
    lines, _ = lex(FEATURE)
    doc = lines[5]
    assert doc.text == "Pass if every check passes.\n  Keep this indent."
    assert doc.location.line == 9


def test_unterminated_doc_string() -> None:
    lines, problems = lex('Feature: F\n  Scenario: S\n    Then x\n      """\n      text\n')
    assert [p.code for p in problems] == ["S003"]
    assert problems[0].location is not None and problems[0].location.line == 4
    assert lines[-1].kind == "doc" and lines[-1].text == "text"


def test_tab_and_odd_indentation_are_reported_together() -> None:
    lines, problems = lex("Feature: F\n\tScenario: S\n   Then x\n  Scenario: T\n")
    assert [(p.code, p.location.line if p.location else 0) for p in problems] == [
        ("S001", 2),
        ("S002", 3),
    ]
    assert all(isinstance(p, SyntaxProblem) for p in problems)
    assert [x.text for x in lines] == ["Feature: F", "Scenario: T"]


def test_windows_line_endings() -> None:
    lines, problems = lex("Feature: F\r\n  Scenario: S\r\n    Then x\r\n")
    assert problems == []
    assert [x.text for x in lines] == ["Feature: F", "Scenario: S", "Then x"]
    assert isinstance(lines[0], RawLine)
