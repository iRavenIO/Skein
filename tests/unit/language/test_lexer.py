from skein.language.errors import SyntaxProblem
from skein.language.lexer import RawLine, lex

FEATURE = """\
# a comment
@needs:network:internal @team
FEATURE: Route
  Sends each MR.

  SCENARIO: Main
    # indented comment
    THEN judge the fix with the rubric
      \"\"\"
      Pass if every check passes.
        Keep this indent.
      \"\"\"
    GO to [Other]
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
    assert lines[1].text == "FEATURE: Route"
    assert lines[4].location.line == 8 and lines[4].location.column == 5
    assert lines[4].location.file == "f.feature"


def test_comments_and_blank_lines_are_dropped() -> None:
    lines, _ = lex("\n# x\n   \nFEATURE: F\n  # y\n")
    assert [x.text for x in lines] == ["FEATURE: F"]


def test_tags() -> None:
    lines, _ = lex(FEATURE)
    assert lines[0].tags == ("needs:network:internal", "team")


def test_bad_tag() -> None:
    lines, problems = lex("@ok notatag\nFEATURE: F\n")
    assert [p.code for p in problems] == ["S004"]
    assert [x.text for x in lines] == ["FEATURE: F"]


def test_doc_string_keeps_inner_indentation() -> None:
    lines, _ = lex(FEATURE)
    doc = lines[5]
    assert doc.text == "Pass if every check passes.\n  Keep this indent."
    assert doc.location.line == 9


def test_unterminated_doc_string() -> None:
    lines, problems = lex('FEATURE: F\n  SCENARIO: S\n    THEN x\n      """\n      text\n')
    assert [p.code for p in problems] == ["S003"]
    assert problems[0].location is not None and problems[0].location.line == 4
    assert lines[-1].kind == "doc" and lines[-1].text == "text"


def test_tab_and_odd_indentation_are_reported_together() -> None:
    lines, problems = lex("FEATURE: F\n\tScenario: S\n   THEN x\n  SCENARIO: T\n")
    assert [(p.code, p.location.line if p.location else 0) for p in problems] == [
        ("S001", 2),
        ("S002", 3),
    ]
    assert all(isinstance(p, SyntaxProblem) for p in problems)
    assert [x.text for x in lines] == ["FEATURE: F", "SCENARIO: T"]


def test_windows_line_endings() -> None:
    lines, problems = lex("FEATURE: F\r\n  SCENARIO: S\r\n    THEN x\r\n")
    assert problems == []
    assert [x.text for x in lines] == ["FEATURE: F", "SCENARIO: S", "THEN x"]
    assert isinstance(lines[0], RawLine)


def test_table_rows_become_cells() -> None:
    text = "FEATURE: F\n  | a |\n  |  x  | y | z |\n  | a \\| b | c |\n"
    lines, problems = lex(text)
    assert problems == []
    rows = [x for x in lines if x.kind == "table"]
    assert [x.cells for x in rows] == [("a",), ("x", "y", "z"), ("a | b", "c")]
    assert rows[0].indent == 1 and rows[0].text == "| a |"
    assert lines[0].cells == ()


def test_a_table_row_must_end_with_a_bar() -> None:
    lines, problems = lex("FEATURE: F\n  | a | b\n  | c \\|\n")
    assert [p.code for p in problems] == ["S077", "S077"]
    assert problems[0].hint == "End every table row with |."
    assert problems[0].location is not None and problems[0].location.line == 2
    assert [x.kind for x in lines] == ["line"]


def test_a_bar_line_in_a_doc_string_is_text() -> None:
    text = 'FEATURE: F\n  THEN x\n    """\n    | not | a table\n    """\n'
    lines, problems = lex(text)
    assert problems == [] and [x.kind for x in lines] == ["line", "line", "doc"]
    assert lines[2].text == "| not | a table"
