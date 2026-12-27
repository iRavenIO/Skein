from datetime import timedelta

import pytest

from skein.model.binding import Reference, Template
from skein.model.definitions import ParamDef
from skein.sdk.patterns import accepts, compile_pattern, convert_literal
from skein.sdk.step import File


def test_parameter_definitions() -> None:
    pattern = compile_pattern("comment {text} on {mr:int}")
    assert pattern.params == (ParamDef("text"), ParamDef("mr", "int"))
    assert pattern.match("comment hello on 42") == {"text": "hello", "mr": "42"}


def test_laziness_tries_later_splits_for_typed_parameters() -> None:
    pattern = compile_pattern("comment {text} on {mr:int}")
    assert pattern.match("comment work on this on 42") == {"text": "work on this", "mr": "42"}
    assert pattern.match("comment work on this on {input.mr}") == {
        "text": "work on this",
        "mr": Reference("input", ("mr",)),
    }
    assert pattern.match("comment hello on invalid") == {"text": "hello", "mr": "invalid"}


def test_untyped_parameters_are_lazy() -> None:
    assert compile_pattern("put {a} on {b}").match("put one on two on three") == {
        "a": "one",
        "b": "two on three",
    }


@pytest.mark.parametrize(
    "sentence", ["Collect the files", "collect the files", "collect   the files"]
)
def test_case_and_spaces(sentence: str) -> None:
    assert compile_pattern("Collect  the files").match(sentence) == {}


@pytest.mark.parametrize(
    "sentence", ["COLLECT the files", "collect The files", "collect the files now", "collect", ""]
)
def test_nonmatching_sentences(sentence: str) -> None:
    assert compile_pattern("collect the files").match(sentence) is None


def test_references_and_templates() -> None:
    pattern = compile_pattern("comment {text} on {mr:int}")
    assert pattern.match('comment "MR {input.mr} is ready" on {input.mr}') == {
        "text": Template(('"MR ', Reference("input", ("mr",)), ' is ready"')),
        "mr": Reference("input", ("mr",)),
    }
    assert compile_pattern("read {value:json}").match("read {collect.data?}") == {
        "value": Reference("ref", ("collect", "data"), True)
    }
    # A reference of one part is valid for the pattern now (docs/20 · Names and references).
    assert pattern.match("comment {bad} on 42") == {
        "text": Reference("ref", ("bad",)),
        "mr": "42",
    }
    assert pattern.match("comment {bad..name} on 42") is None
    assert pattern.match("comment \x000\x00 on 42") is None


@pytest.mark.parametrize(
    "type_name,raw,expected",
    [
        ("str", "a message", "a message"),
        ("int", "-42", -42),
        ("float", "1.5e2", 150.0),
        ("duration", "10 s", timedelta(seconds=10)),
        ("duration", "500ms", timedelta(milliseconds=500)),
        ("duration", "2h", timedelta(hours=2)),
        ("list", "low, medium, high", ["low", "medium", "high"]),
        ("file", "data/checks.yaml", File("data/checks.yaml")),
        ("files", "data/*.json", "data/*.json"),
    ],
)
def test_literal_types(type_name: str, raw: str, expected: object) -> None:
    assert convert_literal(raw, type_name) == expected
    assert compile_pattern(f"use {{value:{type_name}}}").match(f"use {raw}") == {"value": raw}


@pytest.mark.parametrize(
    "type_name,raw",
    [
        ("int", "1.5"),
        ("int", "one"),
        ("float", "nan"),
        ("float", "1e999"),
        ("duration", "tomorrow"),
        ("duration", "-1s"),
        ("duration", "9" * 400 + "d"),
        ("file", ""),
        ("files", "\x00"),
        ("json", '{"x": 1}'),
        ("unknown", "x"),
    ],
)
def test_invalid_literals(type_name: str, raw: str) -> None:
    with pytest.raises(ValueError):
        convert_literal(raw, type_name)


@pytest.mark.parametrize(
    "pattern",
    ["", "use {}", "use {x:bool}", "use {x", "use x}", "{x}{y}", "{x} {x}", "use {bad.name}"],
)
def test_invalid_patterns(pattern: str) -> None:
    with pytest.raises(ValueError):
        compile_pattern(pattern)


@pytest.mark.parametrize(
    "type_name,python_type,expected",
    [
        ("str", dict, True),
        ("json", list, True),
        ("int", int, True),
        ("int", float, True),
        ("float", int, True),
        ("float", float, True),
        ("int", bool, False),
        ("float", str, False),
        ("duration", timedelta, True),
        ("duration", int, False),
        ("list", list, True),
        ("list", tuple, False),
        ("file", File, True),
        ("file", str, False),
        ("files", list, True),
    ],
)
def test_reference_types(type_name: str, python_type: type, expected: bool) -> None:
    assert accepts(type_name, python_type) is expected


def test_unknown_reference_type() -> None:
    with pytest.raises(ValueError):
        accepts("unknown", str)


@pytest.mark.parametrize("type_name", ["int", "float", "duration", "list", "file", "files", "json"])
def test_templates_are_only_allowed_for_str(type_name: str) -> None:
    assert compile_pattern(f"use {{value:{type_name}}}").match("use prefix {input.value}") is None
