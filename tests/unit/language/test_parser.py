from datetime import timedelta

import pytest

from skein.language.keywords import KeywordTable, match_keyword
from skein.language.parser import parse, parse_duration
from skein.model.binding import Reference
from skein.model.feature import (
    CodeCondition,
    Each,
    Fail,
    Feature,
    GoTo,
    Line,
    OutputCondition,
    RetrySpec,
    Return,
    Run,
)
from skein.model.plan import Problem


def ok(text: str, keywords: KeywordTable) -> Feature:
    feature, problems = parse(text, keywords, "t.feature")
    assert problems == [], problems
    assert feature is not None
    return feature


def codes(text: str, keywords: KeywordTable) -> list[tuple[str, int]]:
    _, problems = parse(text, keywords, "t.feature")
    return [(p.code, p.location.line if p.location else 0) for p in problems]


def first_line(body: str, keywords: KeywordTable) -> Line:
    feature = ok("Feature: F\n  Scenario: S\n" + body, keywords)
    return feature.scenarios[0].lines[0]


# -- keywords ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("keyword", "kind"), [("When", "start"), ("Then", "task"), ("Wait", "wait")]
)
def test_step_keywords(keywords: KeywordTable, keyword: str, kind: str) -> None:
    line = first_line(f"    {keyword} do the thing with {{input.x}}\n", keywords)
    assert (line.keyword, line.written_keyword, line.kind) == (keyword, keyword, kind)
    assert line.text == "do the thing with {input.x}" and line.control is None


def test_watch_keyword_in_background(keywords: KeywordTable) -> None:
    feature = ok(
        "Feature: F\n  Background:\n    Watch every step\n    On fail go to: R\n"
        "  Scenario: R\n    Then x\n",
        keywords,
    )
    bg = feature.background
    assert [w.text for w in bg.watch_lines] == ["every step"]
    assert bg.watch_lines[0].kind == "watch" and bg.on_fail == "R"


def test_and_but_take_the_keyword_above(keywords: KeywordTable) -> None:
    feature = ok("Feature: F\n  Scenario: S\n    Wait a\n    And b\n    But c\n", keywords)
    lines = feature.scenarios[0].lines
    assert [(x.keyword, x.written_keyword, x.kind) for x in lines] == [
        ("Wait", "Wait", "wait"),
        ("Wait", "And", "wait"),
        ("Wait", "But", "wait"),
    ]


def test_keyword_needs_a_word_boundary(keywords: KeywordTable) -> None:
    assert match_keyword("Thenx", keywords) is None
    assert match_keyword("Runner", keywords) is None
    assert match_keyword("Go to: X", keywords) == ("Go to:", "X")
    assert match_keyword('Fail with "r"', keywords) == ("Fail with", '"r"')


def test_longest_keyword_wins() -> None:
    table = {"Fail": "task", "Fail with": "scenario", "Go": "task", "Go to:": "scenario"}
    assert match_keyword('Fail with "x"', table) == ("Fail with", '"x"')
    assert match_keyword("Go to: S", table) == ("Go to:", "S")
    assert match_keyword("Fail hard", table) == ("Fail", "hard")


# -- control lines ----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "control"),
    [
        ("Go to: Assign reviewers", GoTo("Assign reviewers")),
        ('Run "Score"', Run("Score")),
        (
            'Each check in {list_checks.checks} run "Score one check"',
            Each("check", Reference("ref", ("list_checks", "checks")), "Score one check"),
        ),
        ("Return {score.value}", Return(Reference("ref", ("score", "value")))),
        ('Fail with "no reviewers"', Fail("no reviewers")),
    ],
)
def test_control_lines(keywords: KeywordTable, text: str, control: object) -> None:
    line = first_line(f"    {text}\n", keywords)
    assert line.control == control and line.kind == "scenario"


@pytest.mark.parametrize(
    "text",
    ["Go to:", "Run Score", 'Each check run "S"', "Return score.value", "Fail with reason"],
)
def test_malformed_control_lines(keywords: KeywordTable, text: str) -> None:
    assert codes(f"Feature: F\n  Scenario: S\n    {text}\n", keywords) == [("S020", 3)]


# -- sub-lines ----------------------------------------------------------------


def test_as_retry_timeout_with(keywords: KeywordTable) -> None:
    line = first_line(
        "    Then collect {input.mr}\n"
        "      As: collect\n"
        "      Retry 5 times every 10 s\n"
        "      Timeout 2 h\n"
        "      With gitlab = gitlab_public\n",
        keywords,
    )
    sub = line.sublines
    assert sub.as_name == "collect"
    assert sub.retry == RetrySpec(5, timedelta(seconds=10))
    assert sub.timeout == timedelta(hours=2)
    assert sub.with_drivers == {"gitlab": "gitlab_public"}


def test_routes(keywords: KeywordTable) -> None:
    line = first_line(
        "    Then judge\n"
        "      On high_risk go to: Ask\n"
        "      On 2 go to: Ask\n"
        "      On total < 60 go to: Fix\n"
        '      On risk is not "low" go to: Fix\n'
        "      On ok is true go to: Done, at most 3 times\n"
        "      On names contains alice go to: Fix, at most 1 time\n"
        "      On fail go to: Recover\n",
        keywords,
    )
    routes = line.sublines.routes
    assert [r.condition for r in routes] == [
        CodeCondition("high_risk"),
        CodeCondition(2),
        OutputCondition("total", "<", 60),
        OutputCondition("risk", "is not", "low"),
        OutputCondition("ok", "is", True),
        OutputCondition("names", "contains", "alice"),
    ]
    assert [r.cap for r in routes] == [None, None, None, None, 3, 1]
    assert [r.target for r in routes] == ["Ask", "Ask", "Fix", "Fix", "Done", "Fix"]
    assert line.sublines.on_fail == "Recover"
    assert routes[2].location.line == 6


def test_keep_going_and_doc_string(keywords: KeywordTable) -> None:
    feature = ok(
        "Feature: F\n  Scenario: S\n"
        '    Each x in {input.xs} run "T"\n      Keep going\n'
        '    Then judge\n      """\n      Pass if fine.\n      """\n'
        "  Scenario: T\n    Then y\n",
        keywords,
    )
    each, judge = feature.scenarios[0].lines
    assert each.sublines.keep_going is True
    assert judge.sublines.doc_string == "Pass if fine."


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("10 s", 10), ("2h", 7200), ("500 ms", 0.5), ("1.5 min", 90), ("3 d", 259200)],
)
def test_durations(value: str, seconds: float) -> None:
    assert parse_duration(value) == timedelta(seconds=seconds)


def test_subline_problems(keywords: KeywordTable) -> None:
    text = (
        "Feature: F\n  Scenario: S\n    Then x\n"
        "      As: a\n"
        "      As: b\n"  # 5 twice
        "      Timeout soon\n"  # 6 bad duration
        "      Keep going\n"  # 7 not under Each
        "      Please hurry\n"  # 8 unknown
        "      On fail go to: R, at most 2 times\n"  # 9 cap on fail
        "      On the moon go to: R\n"  # 10 bad condition
    )
    assert codes(text, keywords) == [
        ("S031", 5),
        ("S032", 6),
        ("S033", 7),
        ("S030", 8),
        ("S030", 9),
        ("S030", 10),
    ]


# -- structure rules ----------------------------------------------------------


def test_feature_description_and_tags(keywords: KeywordTable) -> None:
    feature = ok(
        "@needs:network:internal\nFeature: Route\n  Sends each MR.\n  Second line.\n\n"
        "  @needs:gpu\n  Scenario: Main\n    @needs:container\n    Then x\n",
        keywords,
    )
    assert feature.name == "Route" and feature.tags == ("needs:network:internal",)
    assert feature.description == "Sends each MR.\nSecond line."
    scenario = feature.scenarios[0]
    assert scenario.tags == ("needs:gpu",) and scenario.lines[0].tags == ("needs:container",)


def test_feature_must_come_first(keywords: KeywordTable) -> None:
    feature, problems = parse("Scenario: S\n  Then x\n", keywords)
    assert feature is None and [p.code for p in problems] == ["S063"]


def test_empty_file(keywords: KeywordTable) -> None:
    feature, problems = parse("", keywords)
    assert feature is None and [p.code for p in problems] == ["S063"]


def test_background_rules(keywords: KeywordTable) -> None:
    text = (
        "Feature: F\n  Background:\n    Watch a\n  Background:\n    Watch b\n"
        "  Scenario: S\n    Then x\n  Background:\n    Watch c\n"
    )
    assert codes(text, keywords) == [("S064", 4), ("S064", 8)]
    late = "Feature: F\n  Scenario: S\n    Then x\n  Background:\n    Watch c\n"
    assert codes(late, keywords) == [("S065", 4)]


def test_unique_scenario_names(keywords: KeywordTable) -> None:
    text = "Feature: F\n  Scenario: S\n    Then x\n  Scenario: S\n    Then y\n"
    assert codes(text, keywords) == [("S062", 4)]


def test_return_only_last(keywords: KeywordTable) -> None:
    text = "Feature: F\n  Scenario: S\n    Return {a.b}\n    Then x\n"
    assert codes(text, keywords) == [("S061", 3)]


def test_and_as_first_line(keywords: KeywordTable) -> None:
    assert codes("Feature: F\n  Scenario: S\n    And x\n", keywords) == [("S060", 3)]
    assert codes("Feature: F\n  Background:\n    But x\n", keywords) == [("S060", 3)]


def test_line_without_keyword(keywords: KeywordTable) -> None:
    assert codes("Feature: F\n  Scenario: S\n    collect the files\n", keywords) == [("S066", 3)]


def test_placement_by_kind_is_not_checked_here(keywords: KeywordTable) -> None:
    ok("Feature: F\n  Scenario: S\n    Then x\n    When y\n    Watch z\n", keywords)


def test_reference_errors_in_step_lines(keywords: KeywordTable) -> None:
    _, problems = parse("Feature: F\n  Scenario: S\n    Then notify {}\n", keywords)
    assert [(p.code, p.location) for p in problems if p.location] == [
        ("S011", problems[0].location)
    ]
    assert problems[0].location is not None and problems[0].location.column == 17


def test_too_deep_and_dangling_tags(keywords: KeywordTable) -> None:
    text = "Feature: F\n  Scenario: S\n        Then x\n    Then y\n    @needs:gpu\n"
    assert codes(text, keywords) == [("S050", 3), ("S040", 5)]


def test_many_errors_are_all_reported_in_line_order(keywords: KeywordTable) -> None:
    text = (
        "Feature: F\n"  # 1
        "  Scenario: S\n"  # 2
        "    And first\n"  # 3 S060
        "\tThen tab\n"  # 4 S001
        "    collect without keyword\n"  # 5 S066
        "    Then fine\n"  # 6
        "      Timeout never\n"  # 7 S032
        "  Scenario: S\n"  # 8 S062
        "    Run Score\n"  # 9 S020
    )
    found = codes(text, keywords)
    assert found == [("S060", 3), ("S001", 4), ("S066", 5), ("S032", 7), ("S062", 8), ("S020", 9)]
    feature, problems = parse(text, keywords)
    assert feature is not None and len(feature.scenarios) == 2
    assert all(isinstance(p, Problem) for p in problems)
