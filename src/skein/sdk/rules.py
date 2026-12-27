"""Validation rules of step parameters and outputs (docs/20 · Validation rules).

A rule string is rules separated by `|`: `required|in:replied,escalated|convert`. `parse`
reads it, `check` applies it to a value (converting it first when the rules ask for it),
`type_name` gives the output type the rules stand for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

TYPE_RULES = ("text", "int", "number", "bool", "list", "dict")
PLAIN_RULES = ("required", *TYPE_RULES, "email", "url", "convert")
ARGUMENT_RULES = ("date", "in", "min", "max", "regex")
# Words that only a rule string uses; `int`, `bool`, `list` and `dict` alone stay type names.
RULE_ONLY_WORDS = frozenset({"required", "text", "number", "email", "url", "convert"})
_TYPES = {
    "text": "str",
    "date": "str",
    "email": "str",
    "url": "str",
    "in": "str",
    "int": "int",
    "number": "float",
    "bool": "bool",
    "list": "list",
    "dict": "dict",
}
_DATE_TOKENS = {"Y": "%Y", "m": "%m", "d": "%d", "H": "%H", "i": "%M", "s": "%S"}
_DATE_CONVERT = ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d.%m.%Y")
_TRUE = {"true", "yes", "1"}
_FALSE = {"false", "no", "0"}


@dataclass(frozen=True)
class Rule:
    name: str
    argument: str = ""


@dataclass(frozen=True)
class Rules:
    """The rules of one value, in order, and the text they were read from."""

    text: str
    rules: tuple[Rule, ...] = ()

    def has(self, name: str) -> bool:
        return any(rule.name == name for rule in self.rules)

    def argument(self, name: str) -> str:
        return next((rule.argument for rule in self.rules if rule.name == name), "")


def is_rule_text(text: str) -> bool:
    """Whether an `outputs` string is a rule string and not a type name: it has `|` or `:`,
    or it is a word only rules use (`outputs={"n": "int"}` stays a type)."""
    return "|" in text or ":" in text or text in RULE_ONLY_WORDS


def parse(text: str) -> Rules:
    """The rules of a rule string. `ValueError` names the bad rule."""
    rules: list[Rule] = []
    rest = text
    if text.endswith("|") and "regex:" not in text:
        raise ValueError(f"rule string {text!r} ends with a |")
    while rest:
        if rest.startswith("regex:"):  # its pattern is everything after it, `|` included
            pattern = rest[len("regex:") :]
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"rule regex:{pattern}: {error}") from None
            rules.append(Rule("regex", pattern))
            break
        piece, _, rest = rest.partition("|")
        name, colon, argument = piece.partition(":")
        if name in PLAIN_RULES and not colon:
            rules.append(Rule(name))
        elif name in ARGUMENT_RULES and colon and argument:
            _check_argument(name, argument, piece)
            rules.append(Rule(name, argument))
        else:
            raise ValueError(f"rule {piece!r} is not one of {_known()}")
    if not rules:
        raise ValueError(f"rule string {text!r} has no rule")
    if sum(1 for rule in rules if rule.name in TYPE_RULES) > 1:
        raise ValueError(f"rule string {text!r} has more than one type rule")
    return Rules(text, tuple(rules))


def _known() -> str:
    return ", ".join([*PLAIN_RULES, "date:<format>", "in:a,b", "min:n", "max:n", "regex:<pattern>"])


def _check_argument(name: str, argument: str, piece: str) -> None:
    if name in ("min", "max"):
        try:
            float(argument)
        except ValueError:
            raise ValueError(f"rule {piece!r} needs a number") from None
    elif name == "in" and not [v for v in argument.split(",") if v]:
        raise ValueError(f"rule {piece!r} needs values")


def type_name(rules: Rules) -> str:
    """The output type the rules stand for: that of the type rule, else `str`."""
    for rule in rules.rules:
        if rule.name in _TYPES:
            return _TYPES[rule.name]
    return "str"


def _strptime(argument: str) -> str:
    return "".join(_DATE_TOKENS.get(c, "%%" if c == "%" else c) for c in argument)


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _convert(value: Any, rules: Rules) -> Any:
    """The value changed as `convert` says, where it can be changed."""
    if isinstance(value, str):
        value = value.strip()
    kind = next((rule.name for rule in rules.rules if rule.name in TYPE_RULES), None)
    try:
        if kind == "int" and isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value):
            return int(value)
        if kind == "number" and (
            _is_number(value)
            or (isinstance(value, str) and re.fullmatch(r"[+-]?\d+(\.\d+)?", value))
        ):
            return float(value)
        if kind == "bool" and isinstance(value, str | int):
            word = str(value).lower()
            if word in _TRUE | _FALSE:
                return word in _TRUE
    except ValueError:
        return value
    if rules.has("in") and isinstance(value, str):
        allowed = rules.argument("in").split(",")
        found = [item for item in allowed if item.lower() == value.lower()]
        return found[0] if found else value
    if rules.has("date") and isinstance(value, str):
        wanted = _strptime(rules.argument("date"))
        for pattern in (wanted, "%Y-%m-%dT%H:%M:%S", *_DATE_CONVERT):
            try:
                return datetime.strptime(value, pattern).strftime(wanted)
            except ValueError:
                continue
    return value


def check(value: Any, rules: Rules) -> tuple[Any, list[str]]:
    """The converted value and the broken rules, each as a short message."""
    if rules.has("convert"):
        value = _convert(value, rules)
    broken: list[str] = []
    empty = _empty(value)
    if rules.has("required") and empty:
        return value, ["required"]
    if empty:
        return value, []  # without `required`, an empty value passes every other rule
    for rule in rules.rules:
        message = _broken(value, rule)
        if message is not None:
            broken.append(message)
    return value, broken


def _broken(value: Any, rule: Rule) -> str | None:
    name, argument = rule.name, rule.argument
    if name == "text" and not isinstance(value, str):
        return "not text"
    if name == "int" and (isinstance(value, bool) or not isinstance(value, int)):
        return "not a whole number"
    if name == "number" and not _is_number(value):
        return "not a number"
    if name == "bool" and not isinstance(value, bool):
        return "not true or false"
    if name == "list" and not isinstance(value, list):
        return "not a list"
    if name == "dict" and not isinstance(value, dict):
        return "not a dict"
    if name == "date":
        try:
            datetime.strptime(str(value), _strptime(argument))
        except ValueError:
            return f"not a date as {argument}"
    if name == "email" and not (
        isinstance(value, str) and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value)
    ):
        return "not an email address"
    if name == "url":
        parsed = urlparse(value) if isinstance(value, str) else None
        if parsed is None or parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "not a URL"
    if name == "in" and str(value) not in argument.split(","):
        return f"not one of {', '.join(argument.split(','))}"
    if name in ("min", "max"):
        return _bounds(value, name, float(argument), argument)
    if name == "regex" and not (isinstance(value, str) and re.fullmatch(argument, value)):
        return f"does not match {argument}"
    return None


def _bounds(value: Any, name: str, limit: float, argument: str) -> str | None:
    if isinstance(value, str | list | dict):
        measure = len(value)
        unit = "length"
    elif _is_number(value):
        measure = value
        unit = "value"
    else:
        return "has no length or value to compare"
    if name == "min" and measure < limit:
        return f"{unit} below {argument}"
    if name == "max" and measure > limit:
        return f"{unit} above {argument}"
    return None


def failed(broken: dict[str, list[str]]) -> str:
    """The message of a line: every broken rule of every value (docs/20)."""
    return "; ".join(f"{name}: {', '.join(found)}" for name, found in broken.items() if found)
