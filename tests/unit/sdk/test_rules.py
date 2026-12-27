"""Validation rules: parse, check, convert, type names."""

from typing import Any

import pytest

from skein import then
from skein.sdk import rules
from skein.sdk.contract import step_hash


def run(text: str, value: Any) -> tuple[Any, list[str]]:
    return rules.check(value, rules.parse(text))


@pytest.mark.parametrize(
    ("text", "good", "bad"),
    [
        ("required", "x", [None, "", [], {}]),
        ("text", "x", [1, ["a"]]),
        ("int", 3, ["3", 3.5, True]),
        ("number", 2.5, ["2", True]),
        ("bool", True, ["yes", 1]),
        ("list", [1], ["a", {}]),
        ("dict", {"a": 1}, [[], "a"]),
        ("date:Y-m-d", "2026-02-03", ["03/02/2026", "2026-13-01"]),
        ("date:d.m.Y H:i:s", "03.02.2026 10:11:12", ["2026-02-03"]),
        ("email", "a@b.co", ["a@b", "a b@c.de", "a@@b.co", "x"]),
        ("url", "https://example.com/x", ["example.com", "ftp://x.org", "http://"]),
        ("in:replied,escalated", "replied", ["other", "Replied"]),
        ("min:2", "ab", ["a"]),
        ("max:3", "abc", ["abcd"]),
        ("min:2|max:3", [1, 2], [[1], [1, 2, 3, 4]]),
        ("regex:[a-z]+", "abc", ["ABC", "abc1"]),
    ],
)
def test_every_rule_passes_and_breaks(text: str, good: Any, bad: list[Any]) -> None:
    assert run(text, good) == (good, [])
    for value in bad:
        if text == "required" or value not in (None, "", [], {}):
            assert run(text, value)[1], (text, value)


def test_min_and_max_on_numbers_and_on_other_values() -> None:
    assert run("min:5", 5) == (5, []) and run("min:5", 4)[1] == ["value below 5"]
    assert run("max:5", 6)[1] == ["value above 5"]
    assert run("min:2", True)[1] == ["has no length or value to compare"]
    assert run("max:2", "abc")[1] == ["length above 2"]


def test_an_empty_value_passes_every_rule_but_required() -> None:
    empties: list[Any] = [None, "", [], {}]
    for value in empties:
        assert run("int|min:3", value)[1] == []
        assert run("required|int", value) == (value, ["required"])


def test_regex_takes_the_rest_of_the_text_pipes_included() -> None:
    assert run("required|regex:a|b", "a") == ("a", [])
    assert run("required|regex:a|b", "c")[1] == ["does not match a|b"]
    assert [r.name for r in rules.parse("text|regex:x|y|z").rules] == ["text", "regex"]


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ("convert|text", "  hi  ", "hi"),
        ("convert|int", "12", 12),
        ("convert|int", " -7 ", -7),
        ("convert|number", 3, 3.0),
        ("convert|number", "2.5", 2.5),
        ("convert|bool", "Yes", True),
        ("convert|bool", "0", False),
        ("convert|bool", 1, True),
        ("convert|in:replied,escalated", "REPLIED", "replied"),
        ("convert|date:Y-m-d", "2026/02/03", "2026-02-03"),
        ("convert|date:Y-m-d", "03-02-2026", "2026-02-03"),
        ("convert|date:Y-m-d", "03.02.2026", "2026-02-03"),
        ("convert|date:Y-m-d", "2026-02-03T10:00:00", "2026-02-03"),
        ("convert|date:d/m/Y", "2026-02-03", "03/02/2026"),
    ],
)
def test_convert_for_every_type(text: str, value: Any, expected: Any) -> None:
    converted, broken = run(text, value)
    assert (converted, broken) == (expected, []) and type(converted) is type(expected)


def test_convert_leaves_what_cannot_be_changed_to_the_other_rules() -> None:
    assert run("convert|int", "abc") == ("abc", ["not a whole number"])
    assert run("convert|bool", "maybe")[1] == ["not true or false"]
    assert run("convert|in:a,b", "c")[1] == ["not one of a, b"]


@pytest.mark.parametrize(
    "text",
    ["", "nothing", "int|text", "date", "in:", "min:x", "regex:(", "required|"],
)
def test_a_rule_string_that_does_not_parse(text: str) -> None:
    with pytest.raises(ValueError):
        rules.parse(text)


@pytest.mark.parametrize(
    ("text", "type_name"),
    [
        ("required|text|max:3", "str"),
        ("in:a,b", "str"),
        ("date:Y", "str"),
        ("email", "str"),
        ("url", "str"),
        ("int", "int"),
        ("number|min:1", "float"),
        ("bool", "bool"),
        ("list", "list"),
        ("dict", "dict"),
        ("required", "str"),
        ("in:1,2|int", "int"),
    ],
)
def test_type_name(text: str, type_name: str) -> None:
    assert rules.type_name(rules.parse(text)) == type_name


def test_which_texts_are_rules_and_which_are_types() -> None:
    for text in ("int", "bool", "list", "dict", "str", "list[str]", "File", "Rows"):
        assert not rules.is_rule_text(text)
    for text in ("required", "text", "number", "email", "url", "convert", "int|min:1", "min:1"):
        assert rules.is_rule_text(text)


def test_the_message_lists_every_broken_rule_of_every_value() -> None:
    assert rules.failed({"issue": ["required"], "status": ["not one of replied, escalated"]}) == (
        "issue: required; status: not one of replied, escalated"
    )


def test_a_step_with_rules_defines_its_contract() -> None:
    @then(
        "write {issue}",
        rules={"issue": "required|text|max:20"},
        outputs={"status": "required|in:a,b|convert", "n": "int", "size": "int|min:1"},
    )
    def write(ctx: Any, issue: str) -> None: ...

    step = write.to_def()
    assert step.rules == {"issue": "required|text|max:20"}
    assert step.output_rules == {"status": "required|in:a,b|convert", "size": "int|min:1"}
    assert step.outputs == {"status": "str", "n": "int", "size": "int"}

    @then("write {issue}", rules={"issue": "required|text|max:21"}, outputs={"status": "str"})
    def changed(ctx: Any, issue: str) -> None: ...

    @then("write {issue}", rules={"issue": "required|text|max:20"}, outputs={"status": "str"})
    def same(ctx: Any, issue: str) -> None: ...

    assert step_hash(changed.to_def()) != step_hash(same.to_def())


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"rules": {"issue": "required|nonsense"}}, "write.*rules\\['issue'\\].*nonsense"),
        ({"rules": {"other": "required"}}, "unknown parameter 'other'"),
        ({"outputs": {"n": "int|min:x"}}, "outputs\\['n'\\].*needs a number"),
    ],
)
def test_a_rule_that_does_not_parse_fails_when_the_class_is_defined(
    fields: dict[str, Any], message: str
) -> None:
    with pytest.raises(TypeError, match=message):

        @then("write {issue}", **fields)
        def write(ctx: Any, issue: str) -> None: ...
