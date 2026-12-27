"""Route conditions: a code of the step, a bool output, or an output against a value."""

from __future__ import annotations

from typing import Any

from skein.model.definitions import StepDef
from skein.model.feature import Condition
from skein.model.result import Result

NUMERIC = frozenset({"<", "<=", ">", ">="})


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def convert(literal: Any, type_name: str) -> Any:
    """The literal of a route as a value of the output's type (`any`: as it is written)."""
    if type_name == "str":
        return str(literal).lower() if isinstance(literal, bool) else str(literal)
    if type_name in ("int", "float"):
        if not _number(literal):
            raise ValueError(f"{literal!r} is not a number")
        return int(literal) if type_name == "int" and float(literal).is_integer() else literal
    if type_name == "bool" and not isinstance(literal, bool):
        raise ValueError(f"{literal!r} is not true or false")
    return literal


def _is_fallback(condition: Condition, step: StepDef) -> bool:
    """`[fallback]`, unless the step declares an output or a code with that name."""
    return (
        condition.kind == "true"
        and condition.name == "fallback"
        and "fallback" not in step.outputs
        and "fallback" not in step.codes.values()
    )


def matches(condition: Condition, result: Result, step: StepDef) -> bool:
    """Whether the result of the line meets the condition of a route (docs/20 · Conditions).
    `[failed]` is never met by a result: it is the handler of a failed line."""
    kind = condition.kind
    if kind == "failed":
        return False
    if _is_fallback(condition, step):
        return result.is_fallback
    if kind == "code":
        return result.code == int(condition.name)
    if kind in ("true", "false"):
        if step.outputs.get(condition.name) in ("bool", "any"):
            return result.outputs.get(condition.name) is (kind == "true")
        return kind == "true" and step.codes.get(result.code) == condition.name
    if condition.name not in result.outputs:
        return False
    value = result.outputs[condition.name]
    type_name = step.outputs.get(condition.name, "")
    if type_name == "any" and isinstance(value, str):
        type_name = "str"  # `[company = 70]` on the text "70"
    literal = condition.value
    if condition.op in ("=", "!="):
        try:
            equal = bool(value == convert(literal, type_name))
        except ValueError:
            equal = False
        return equal if condition.op == "=" else not equal
    if condition.op in NUMERIC:
        if not (_number(value) and _number(literal)):
            return False
        assert literal is not None
        return bool(
            {
                "<": value < literal,
                "<=": value <= literal,
                ">": value > literal,
                ">=": value >= literal,
            }[condition.op]
        )
    wanted = convert(literal, "str")  # `true` is written so, not as Python writes it
    if isinstance(value, str):
        return wanted in value
    if isinstance(value, list):
        return any(item in (literal, wanted) for item in value)
    return False


def problem(condition: Condition, step: StepDef) -> str | None:
    """Why a route condition cannot work for this step, or None."""
    kind, name = condition.kind, condition.name
    if kind == "failed" or _is_fallback(condition, step):
        return None
    if kind == "code":
        code = int(name)
        if code != 0 and code not in step.codes:
            return f"code {code} is not 0 or a code this step declares"
        return None
    if kind in ("true", "false"):
        is_bool = step.outputs.get(name) in ("bool", "any")
        is_code = name in step.codes.values()
        if is_bool and is_code and kind == "true":
            return f"{name!r} is both a bool output and a code name of this step"
        if kind == "false" and not is_bool:
            return f"{name!r} is not a bool output of this step"
        if not is_bool and not is_code:
            return f"{name!r} is not a bool output or a code this step declares"
        return None
    type_name = step.outputs.get(name)
    if type_name is None:
        return f"{name!r} is not an output of this step"
    if type_name == "any":
        return None
    if condition.op in NUMERIC:
        if type_name not in ("int", "float") or not _number(condition.value):
            return f"{condition.op} needs a number output and a number"
    elif condition.op == "contains":
        if type_name != "str" and not type_name.startswith("list"):
            return "contains needs a str or list output"
    else:
        try:
            convert(condition.value, type_name)
        except ValueError as error:
            return f"cannot compare {name} ({type_name}) with it: {error}"
    return None
