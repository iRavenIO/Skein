# skein: no-migrate  (the S069 cases below write keywords in the syntax of 0.2.0 on purpose)
from datetime import timedelta

import pytest

from skein.language.keywords import KeywordTable, match_keyword, parse_condition, parse_marks
from skein.language.parser import parse, parse_duration
from skein.model.binding import Literal, Reference, Template
from skein.model.feature import (
    ROOT,
    Condition,
    Fail,
    Feature,
    GoTo,
    Line,
    Per,
    RetrySpec,
    Return,
    Run,
)
from skein.model.plan import Problem


def ok(text: str, keywords: KeywordTable) -> Feature:
    feature, problems = parse(text, keywords, "t.skein")
    assert problems == [], problems
    assert feature is not None
    return feature


def codes(text: str, keywords: KeywordTable) -> list[tuple[str, int]]:
    _, problems = parse(text, keywords, "t.skein")
    return [(p.code, p.location.line if p.location else 0) for p in problems]


def first_line(body: str, keywords: KeywordTable) -> Line:
    feature = ok("FLOW: F\n  SCENARIO: S\n" + body, keywords)
    return feature.scenarios[0].lines[0]


# -- keywords ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("keyword", "kind"),
    [
        ("START", "start"),
        ("GIVEN", "task"),
        ("WHEN", "task"),
        ("THEN", "task"),
        ("WAIT", "wait"),
    ],
)
def test_step_keywords(keywords: KeywordTable, keyword: str, kind: str) -> None:
    line = first_line(f"    {keyword} do the thing with {{input.x}}\n", keywords)
    assert (line.keyword, line.written_keyword, line.kind) == (keyword, keyword, kind)
    assert line.text == "do the thing with {input.x}" and line.control is None


def test_watch_keyword_in_background(keywords: KeywordTable) -> None:
    feature = ok(
        "FLOW: F\n  BACKGROUND:\n    WATCH every step\n    ON [failed]\n      GO to [R]\n"
        "  SCENARIO: R\n    THEN x\n",
        keywords,
    )
    bg = feature.background
    assert [w.text for w in bg.watch_lines] == ["every step"]
    assert bg.watch_lines[0].kind == "watch" and bg.handler == "R"


def test_and_but_take_the_keyword_above(keywords: KeywordTable) -> None:
    feature = ok("FLOW: F\n  SCENARIO: S\n    WAIT a\n    AND b\n    BUT c\n", keywords)
    lines = feature.scenarios[0].lines
    assert [(x.keyword, x.written_keyword, x.kind) for x in lines] == [
        ("WAIT", "WAIT", "wait"),
        ("WAIT", "AND", "wait"),
        ("WAIT", "BUT", "wait"),
    ]


def test_keyword_needs_a_word_boundary(keywords: KeywordTable) -> None:
    assert match_keyword("THENx", keywords) is None
    assert match_keyword("RUNNER", keywords) is None
    assert match_keyword("GO to [X]", keywords) == ("GO", "to [X]")
    assert match_keyword('FAIL with "r"', keywords) == ("FAIL", 'with "r"')


def test_longest_keyword_wins() -> None:
    table = {"FAIL": "task", "FAIL WITH": "scenario", "GO": "task", "GO TO": "scenario"}
    assert match_keyword('FAIL WITH "x"', table) == ("FAIL WITH", '"x"')
    assert match_keyword("GO TO S", table) == ("GO TO", "S")
    assert match_keyword("FAIL hard", table) == ("FAIL", "hard")


@pytest.mark.parametrize(
    ("written", "capitals"),
    [
        ("Then x", "THEN"),
        ("then x", "THEN"),
        ("Scenario: S", "SCENARIO:"),
        ("Go to: S", "GO"),
        ("When x", "WHEN"),
        ("As [x]", "AS"),
    ],
)
def test_a_keyword_that_is_not_in_capitals_is_s069(
    keywords: KeywordTable, written: str, capitals: str
) -> None:
    if written.startswith(("Scenario", "As ")):
        text = f"FLOW: F\n  SCENARIO: S\n    THEN a\n      {written}\n"
        line = 4
        if written.startswith("Scenario"):
            text, line = f"FLOW: F\n  {written}\n    THEN a\n", 2
    else:  # a step or control keyword at the start of a block
        text, line = f"FLOW: F\n  SCENARIO: S\n    {written}\n", 3
    _, problems = parse(text, keywords)
    wrong = [p for p in problems if p.code == "S069"]
    assert len(wrong) == 1 and wrong[0].hint is not None and capitals in wrong[0].hint
    assert wrong[0].location is not None and wrong[0].location.line == line


def test_small_letters_of_a_sub_line_keyword_are_ordinary_text(keywords: KeywordTable) -> None:
    line = first_line("    THEN list the files\n      in the folder {input.x}\n", keywords)
    assert line.text == "list the files in the folder {input.x}"


# -- control lines ----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "control"),
    [
        ("GO to [Assign reviewers]", GoTo("Assign reviewers")),
        ("GO back to [Fix] AT MOST 3 TIMES", GoTo("Fix", 3)),
        ("GO to [Fix] again, AT MOST 1 TIMES, please", GoTo("Fix", 1)),
        ("RUN [Score]", Run("Score")),
        ("RETURN {score.value}", Return(Reference("ref", ("score", "value")))),
        ('FAIL with "no reviewers"', Fail("no reviewers")),
    ],
)
def test_control_lines(keywords: KeywordTable, text: str, control: object) -> None:
    line = first_line(f"    {text}\n", keywords)
    assert line.control == control and line.kind == "scenario"


@pytest.mark.parametrize(
    "text",
    [
        "GO to",
        "GO to [A] [B]",
        "RUN Score",
        "RUN [A] [B]",
        "RETURN score.value",
        "RETURN {a.b} {c.d}",
        "FAIL with reason",
        'FAIL "a" "b"',
    ],
)
def test_malformed_control_lines(keywords: KeywordTable, text: str) -> None:
    assert codes(f"FLOW: F\n  SCENARIO: S\n    {text}\n", keywords) == [("S070", 3)]


def test_the_free_text_of_control_lines_is_not_checked(keywords: KeywordTable) -> None:
    line = first_line("    RUN the second part [Score] now, {not a ref\n", keywords)
    assert line.control == Run("Score")


def test_marks_do_not_nest() -> None:
    names, refs, quoted = parse_marks('see [A] and {x.y} and "q [B] {z.w}" then [C]')
    assert (names, quoted) == (["A", "C"], ["q [B] {z.w}"])
    assert refs == [Reference("ref", ("x", "y"))]


# -- continuation -------------------------------------------------------------


def test_a_step_sentence_goes_on_over_lines(keywords: KeywordTable) -> None:
    line = first_line(
        "    THEN the answer to {ticket.issue}\n      is written from {evidence.value}\n"
        "      AS [answer]\n",
        keywords,
    )
    assert line.text == "the answer to {ticket.issue} is written from {evidence.value}"
    assert line.sublines.as_name == "answer"
    three = first_line("    THEN a\n      b\n      c\n", keywords)
    assert three.text == "a b c"


def test_a_continuation_after_a_sub_line_or_under_another_line_is_s071(
    keywords: KeywordTable,
) -> None:
    after = "FLOW: F\n  SCENARIO: S\n    THEN a\n      AS [x]\n      more text\n"
    assert codes(after, keywords) == [("S071", 5)]
    under_run = "FLOW: F\n  SCENARIO: S\n    RUN [T]\n      more text\n  SCENARIO: T\n    THEN a\n"
    assert codes(under_run, keywords) == [("S071", 4)]
    after_run_sub = (
        "FLOW: F\n  SCENARIO: S\n    RUN [T]\n      AS [x]\n      more\n  SCENARIO: T\n    THEN a\n"
    )
    assert codes(after_run_sub, keywords) == [("S071", 5)]


# -- conditions ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "condition"),
    [
        ("failed", Condition("failed")),
        ("valid", Condition("true", "valid")),
        ("!valid", Condition("false", "valid")),
        ("2", Condition("code", "2")),
        ("level = poor", Condition("compare", "level", "=", "poor")),
        ('level = "two words"', Condition("compare", "level", "=", "two words")),
        ("level != poor", Condition("compare", "level", "!=", "poor")),
        ("total < 60", Condition("compare", "total", "<", 60)),
        ("total <= 60", Condition("compare", "total", "<=", 60)),
        ("total > 2.5", Condition("compare", "total", ">", 2.5)),
        ("total >= 60", Condition("compare", "total", ">=", 60)),
        ("ok = true", Condition("compare", "ok", "=", True)),
        ("ok = false", Condition("compare", "ok", "=", False)),
        ("names contains alice", Condition("compare", "names", "contains", "alice")),
    ],
)
def test_conditions(text: str, condition: Condition) -> None:
    assert parse_condition(text) == condition


@pytest.mark.parametrize("text", ["", "a b", "total<60", "total ~ 60", "= 3", "level ="])
def test_a_text_that_is_not_a_condition(text: str) -> None:
    assert parse_condition(text) is None


# -- sub-lines ----------------------------------------------------------------


def test_as_retry_timeout_with(keywords: KeywordTable) -> None:
    line = first_line(
        "    THEN collect {input.mr}\n"
        "      AS [collect]\n"
        "      RETRY 5 TIMES EVERY 10 s\n"
        "      TIMEOUT 2 h\n"
        "      WITH [gitlab_public]\n",
        keywords,
    )
    sub = line.sublines
    assert sub.as_name == "collect"
    assert sub.retry == RetrySpec(5, timedelta(seconds=10))
    assert sub.timeout == timedelta(hours=2)
    assert [found.names for found in sub.withs] == [("gitlab_public",)]
    assert sub.with_drivers == {}  # the planner fills it


def test_routes(keywords: KeywordTable) -> None:
    line = first_line(
        "    THEN judge\n"
        "      ON the risk is [high_risk]\n"
        "        GO to [Ask]\n"
        "      ON [2]\n"
        "        GO to [Ask]\n"
        "      ON [total < 60]\n"
        "        GO to [Fix]\n"
        '      ON [risk != "low"]\n'
        "        GO to [Fix]\n"
        "      ON [ok = true]\n"
        "        GO to [Done] AT MOST 3 TIMES\n"
        "      ON [names contains alice]\n"
        "        GO to [Fix] AT MOST 1 TIMES\n"
        "      ON [!valid]\n"
        "        GO to [Fix]\n"
        "      ON [failed]\n"
        "        GO to [Recover]\n",
        keywords,
    )
    routes = line.sublines.routes
    assert [r.condition for r in routes] == [
        Condition("true", "high_risk"),
        Condition("code", "2"),
        Condition("compare", "total", "<", 60),
        Condition("compare", "risk", "!=", "low"),
        Condition("compare", "ok", "=", True),
        Condition("compare", "names", "contains", "alice"),
        Condition("false", "valid"),
        Condition("failed"),
    ]
    assert [r.cap for r in routes] == [None, None, None, None, 3, 1, None, None]
    assert [r.target for r in routes] == [
        "Ask",
        "Ask",
        "Fix",
        "Fix",
        "Done",
        "Fix",
        "Fix",
        "Recover",
    ]
    assert routes[2].location.line == 8


def test_on_needs_exactly_one_go(keywords: KeywordTable) -> None:
    base = "FLOW: F\n  SCENARIO: S\n    THEN a\n"
    assert codes(base + "      ON [2]\n", keywords) == [("S074", 4)]
    two = base + "      ON [2]\n        GO to [S]\n        GO to [S]\n"
    assert codes(two, keywords) == [("S074", 4)]
    other = base + "      ON [2]\n        THEN b\n"
    assert codes(other, keywords) == [("S074", 4)]
    assert codes(base + "      GO to [S]\n", keywords) == [("S074", 4)]
    assert codes(base + "      ON the thing\n        GO to [S]\n", keywords) == [("S070", 4)]
    assert codes(base + "      ON [a b]\n        GO to [S]\n", keywords) == [("S075", 4)]


def test_doc_string_and_table(keywords: KeywordTable) -> None:
    feature = ok(
        "FLOW: F\n  SCENARIO: S\n"
        '    THEN judge\n      """\n      Pass if fine.\n      """\n'
        "    THEN fill\n      | name | value |\n      | a    | {input.x} |\n"
        "      | b    | x {input.y} z |\n  SCENARIO: T\n    THEN y\n",
        keywords,
    )
    judge, fill = feature.scenarios[0].lines
    assert judge.sublines.doc_string == "Pass if fine."
    table = fill.sublines.table
    assert table is not None and table.header == ("name", "value")
    assert table.rows == (
        (Literal("a"), Reference("input", ("x",))),
        (Literal("b"), Template(("x ", Reference("input", ("y",)), " z"))),
    )


def test_table_problems(keywords: KeywordTable) -> None:
    base = "FLOW: F\n  SCENARIO: S\n    THEN a\n"
    assert codes(base + "      | a | b |\n      | c |\n", keywords) == [("S077", 5)]
    assert codes(base + "      | a | b\n", keywords) == [("S077", 4)]
    both = base + '      """\n      x\n      """\n      | a |\n'
    assert codes(both, keywords) == [("S078", 7)]


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("10 s", 10), ("2h", 7200), ("500 ms", 0.5), ("1.5 min", 90), ("3 d", 259200)],
)
def test_durations(value: str, seconds: float) -> None:
    assert parse_duration(value) == timedelta(seconds=seconds)


def test_subline_problems(keywords: KeywordTable) -> None:
    text = (
        "FLOW: F\n  SCENARIO: S\n    THEN x\n"
        "      AS [a]\n"
        "      AS [b]\n"  # 5 twice
        "      TIMEOUT soon\n"  # 6 bad duration
        "      STOP ON FAILURE\n"  # 7 not under PER
        "      RETRY often\n"  # 8 not a retry
        "      ON [failed]\n"  # 9 no GO
        "      ON [the moon]\n"  # 10 bad condition
        "        GO to [R]\n"
    )
    assert codes(text, keywords) == [
        ("S031", 5),
        ("S032", 6),
        ("S034", 7),
        ("S030", 8),
        ("S074", 9),
        ("S075", 10),
    ]


# -- structure rules ----------------------------------------------------------


def test_feature_description_and_tags(keywords: KeywordTable) -> None:
    feature = ok(
        "FLOW: Route\n  REQUIRES [network:internal]\n  Sends each MR.\n  Second line.\n\n"
        "  SCENARIO: Main\n    REQUIRES [gpu]\n    THEN x\n      REQUIRES [container]\n",
        keywords,
    )
    assert feature.name == "Route" and feature.requires is not None
    assert feature.requires.tags == ("network:internal",)
    assert feature.description == "Sends each MR.\nSecond line."
    scenario = feature.scenarios[0]
    assert scenario.requires is not None and scenario.requires.tags == ("gpu",)
    requires = scenario.lines[0].sublines.requires
    assert requires is not None and requires.tags == ("container",)


def test_feature_must_come_first(keywords: KeywordTable) -> None:
    feature, problems = parse("SCENARIO: S\n  THEN x\n", keywords)
    assert feature is None and [p.code for p in problems] == ["S063"]


def test_empty_file(keywords: KeywordTable) -> None:
    feature, problems = parse("", keywords)
    assert feature is None and [p.code for p in problems] == ["S063"]


def test_background_rules(keywords: KeywordTable) -> None:
    text = (
        "FLOW: F\n  BACKGROUND:\n    WATCH a\n  BACKGROUND:\n    WATCH b\n"
        "  SCENARIO: S\n    THEN x\n  BACKGROUND:\n    WATCH c\n"
    )
    assert codes(text, keywords) == [("S064", 4), ("S064", 8)]
    late = "FLOW: F\n  SCENARIO: S\n    THEN x\n  BACKGROUND:\n    WATCH c\n"
    assert codes(late, keywords) == [("S065", 4)]
    after_root = "FLOW: F\n  THEN x\n  BACKGROUND:\n    WATCH c\n"
    assert codes(after_root, keywords) == [("S065", 3)]


def test_unique_scenario_names(keywords: KeywordTable) -> None:
    text = "FLOW: F\n  SCENARIO: S\n    THEN x\n  SCENARIO: S\n    THEN y\n"
    assert codes(text, keywords) == [("S062", 4)]


def test_scenario_names_have_letters_digits_spaces_underscores_and_hyphens(
    keywords: KeywordTable,
) -> None:
    ok("FLOW: F\n  SCENARIO: Fix it_2-b\n    THEN x\n", keywords)
    assert codes("FLOW: F\n  SCENARIO: Fix (it)\n    THEN x\n", keywords) == [("S073", 2)]
    assert codes("FLOW: F\n  SCENARIO: (root)\n    THEN x\n", keywords) == [("S073", 2)]


def test_return_only_last(keywords: KeywordTable) -> None:
    text = "FLOW: F\n  SCENARIO: S\n    RETURN {a.b}\n    THEN x\n"
    assert codes(text, keywords) == [("S061", 3)]


def test_and_as_first_line(keywords: KeywordTable) -> None:
    assert codes("FLOW: F\n  SCENARIO: S\n    AND x\n", keywords) == [("S060", 3)]
    assert codes("FLOW: F\n  BACKGROUND:\n    BUT x\n", keywords) == [("S060", 3)]
    after_run = "FLOW: F\n  SCENARIO: S\n    RUN [T]\n    AND x\n  SCENARIO: T\n    THEN y\n"
    assert codes(after_run, keywords) == [("S060", 4)]
    root = "FLOW: F\n  AND x\n"
    assert codes(root, keywords) == [("S060", 2)]


def test_line_without_keyword(keywords: KeywordTable) -> None:
    text = "FLOW: F\n  SCENARIO: S\n    THEN a\n    collect the files\n"
    assert codes(text, keywords) == [("S066", 4)]
    assert codes("FLOW: F\n  SCENARIO: S\n    collect the files\n", keywords) == [("S066", 3)]
    assert codes("FLOW: F\n  THEN a\n  collect the files\n", keywords) == [("S066", 3)]


def test_root_lines(keywords: KeywordTable) -> None:
    feature = ok(
        "FLOW: F\n  Description.\n  BACKGROUND:\n    WATCH w\n"
        "  START go\n  RUN [S]\n  SCENARIO: S\n    THEN x\n",
        keywords,
    )
    assert feature.root is not None and feature.root.name == ROOT
    assert [line.text for line in feature.root.lines] == ["go", "[S]"]
    assert feature.root.location.line == 5
    assert [s.name for s in feature.scenarios] == ["S"]
    plain = ok("FLOW: F\n  SCENARIO: S\n    THEN x\n", keywords)
    assert plain.root is None


def test_a_root_line_after_a_scenario_is_s072(keywords: KeywordTable) -> None:
    text = "FLOW: F\n  SCENARIO: S\n    THEN x\n  THEN y\n"
    assert codes(text, keywords) == [("S072", 4)]


def test_placement_by_kind_is_not_checked_here(keywords: KeywordTable) -> None:
    ok("FLOW: F\n  SCENARIO: S\n    THEN x\n    START y\n    WATCH z\n", keywords)


def test_reference_errors_in_step_lines(keywords: KeywordTable) -> None:
    _, problems = parse("FLOW: F\n  SCENARIO: S\n    THEN notify {}\n", keywords)
    assert [(p.code, p.location) for p in problems if p.location] == [
        ("S011", problems[0].location)
    ]
    assert problems[0].location is not None and problems[0].location.column == 17


def test_too_deep_and_dangling_tags(keywords: KeywordTable) -> None:
    text = "FLOW: F\n  SCENARIO: S\n        THEN x\n    THEN y\n    @needs:gpu\n"
    assert codes(text, keywords) == [("S050", 3), ("S040", 5)]


def test_many_errors_are_all_reported_in_line_order(keywords: KeywordTable) -> None:
    text = (
        "FLOW: F\n"  # 1
        "  SCENARIO: S\n"  # 2
        "    AND first\n"  # 3 S060
        "\tTHEN tab\n"  # 4 S001
        "    collect without keyword\n"  # 5 S066
        "    THEN fine\n"  # 6
        "      TIMEOUT never\n"  # 7 S032
        "  SCENARIO: S\n"  # 8 S062
        "    RUN Score\n"  # 9 S070
    )
    found = codes(text, keywords)
    assert found == [("S060", 3), ("S001", 4), ("S066", 5), ("S032", 7), ("S062", 8), ("S070", 9)]
    feature, problems = parse(text, keywords)
    assert feature is not None and len(feature.scenarios) == 2
    assert all(isinstance(p, Problem) for p in problems)


# -- outlines -----------------------------------------------------------------


def test_an_outline_with_every_per_sub_line(keywords: KeywordTable) -> None:
    feature = ok(
        "FLOW: F\n  RUN [T]\n"
        "  SCENARIO OUTLINE: T\n    THEN a {t.x}\n    RETURN {a.b}\n\n"
        "    PER [t] IN {input.items}\n      IN BATCHES OF 10\n      SAMPLE 20\n"
        "      STOP ON FAILURE\n",
        keywords,
    )
    outline = feature.scenarios[0]
    assert outline.outline is True
    assert outline.per == Per(
        "t",
        Reference("input", ("items",)),
        batch=10,
        sample=20,
        stop_on_failure=True,
        location=outline.per.location if outline.per else None,
    )
    assert outline.per is not None and outline.per.location is not None
    assert outline.per.location.line == 7
    chunks = ok(
        "FLOW: F\n  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN a {t}\n"
        "    PER [t] IN {input.f}\n      IN CHUNKS OF 64 MB\n",
        keywords,
    )
    assert chunks.scenarios[0].per is not None
    assert chunks.scenarios[0].per.chunk == 64 * 1024**2
    assert chunks.scenarios[0].per.stop_on_failure is False


def test_per_placement_is_s076(keywords: KeywordTable) -> None:
    in_scenario = "FLOW: F\n  SCENARIO: S\n    THEN a\n    PER [t] IN {input.x}\n"
    assert codes(in_scenario, keywords) == [("S076", 4)]
    none = "FLOW: F\n  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN a\n"
    assert codes(none, keywords) == [("S076", 3)]
    two = (
        "FLOW: F\n  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN a\n"
        "    PER [t] IN {input.x}\n    PER [u] IN {input.y}\n"
    )
    assert codes(two, keywords) == [("S076", 6)]
    middle = "FLOW: F\n  RUN [T]\n  SCENARIO OUTLINE: T\n    PER [t] IN {input.x}\n    THEN a\n"
    assert codes(middle, keywords) == [("S076", 4)]
    root = "FLOW: F\n  THEN a\n  PER [t] IN {input.x}\n"
    assert codes(root, keywords) == [("S076", 3)]
    background = "FLOW: F\n  BACKGROUND:\n    PER [t] IN {input.x}\n  THEN a\n"
    assert codes(background, keywords) == [("S076", 3)]


def test_per_marks_are_s070(keywords: KeywordTable) -> None:
    head = "FLOW: F\n  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN a\n"
    assert codes(head + "    PER [t] {input.x}\n", keywords) == [("S070", 5)]
    assert codes(head + "    PER IN {input.x}\n", keywords) == [("S070", 5)]
    assert codes(head + "    PER [t] IN\n", keywords) == [("S070", 5)]


def test_per_sub_line_problems(keywords: KeywordTable) -> None:
    head = "FLOW: F\n  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN a\n    PER [t] IN {input.x}\n"
    assert codes(head + "      IN BATCHES OF 0\n", keywords) == [("S038", 6)]
    assert codes(head + "      SAMPLE 0\n", keywords) == [("S038", 6)]
    assert codes(head + "      IN CHUNKS OF 64 MiB\n", keywords) == [("S038", 6)]
    both = head + "      IN BATCHES OF 5\n      IN CHUNKS OF 1 KB\n"
    assert codes(both, keywords) == [("S038", 5)]
    assert codes(head + "      SAMPLE 2\n      SAMPLE 3\n", keywords) == [("S031", 7)]
    assert codes(head + "      THEN b\n", keywords) == [("S030", 6)]


def test_an_as_name_has_letters_digits_and_underscores(keywords: KeywordTable) -> None:
    # A name is the first part of a reference ({name.output}) and of a key (scenario.name).
    for bad in ("my answer", "a.b", "x-y", ""):
        text = f"FLOW: F\n  SCENARIO: S\n    THEN a\n      AS [{bad}]\n"
        assert codes(text, keywords) == [("S070", 4)], bad
    assert first_line("    THEN a\n      AS [answer_2]\n", keywords).sublines.as_name == "answer_2"


@pytest.mark.parametrize("value", ["999999999999 d", "1" + "0" * 400 + " s"])
def test_a_duration_too_long_to_hold_is_no_duration(value: str) -> None:
    assert parse_duration(value) is None
