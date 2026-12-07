"""Route conditions: a code of the step, or one of its outputs against a literal."""

from __future__ import annotations

from typing import Any

from skein.model.definitions import StepDef
from skein.model.feature import CodeCondition, OutputCondition
from skein.model.result import Result

NUMERIC = frozenset({"<", "<=", ">", ">="})


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def convert(literal: Any, type_name: str) -> Any:
    """The literal of a route as a value of the output's type."""
    if type_name == "str":
        return str(literal).lower() if isinstance(literal, bool) else str(literal)
    if type_name in ("int", "float"):
        if not _number(literal):
            raise ValueError(f"{literal!r} is not a number")
        return int(literal) if type_name == "int" and float(literal).is_integer() else literal
    if type_name == "bool" and not isinstance(literal, bool):
        raise ValueError(f"{literal!r} is not true or false")
    return literal


def matches(condition: CodeCondition | OutputCondition, result: Result, step: StepDef) -> bool:
    if isinstance(condition, CodeCondition):
        if isinstance(condition.code, int):
            return result.code == condition.code
        return step.codes.get(result.code) == condition.code
    if condition.output not in result.outputs:
        return False
    value = result.outputs[condition.output]
    type_name = step.outputs.get(condition.output, "")
    literal = condition.value
    if condition.op in ("is", "is not"):
        try:
            equal = bool(value == convert(literal, type_name))
        except ValueError:
            equal = False
        return equal if condition.op == "is" else not equal
    if condition.op in NUMERIC:
        if not (_number(value) and _number(literal)):
            return False
        return bool(
            {
                "<": value < literal,
                "<=": value <= literal,
                ">": value > literal,
                ">=": value >= literal,
            }[condition.op]
        )
    if isinstance(value, str):
        return str(literal) in value
    if isinstance(value, list):
        return any(item == literal or item == str(literal) for item in value)
    return False


def problem(condition: CodeCondition | OutputCondition, step: StepDef) -> str | None:
    """Why a route condition cannot work for this step, or None."""
    if isinstance(condition, CodeCondition):
        code = condition.code
        if isinstance(code, int):
            if code != 0 and code not in step.codes:
                return f"code {code} is not 0 or a code this step declares"
        elif code not in step.codes.values():
            return f"{code!r} is not a code this step declares"
        return None
    type_name = step.outputs.get(condition.output)
    if type_name is None:
        return f"{condition.output!r} is not an output of this step"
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
            return f"cannot compare {condition.output} ({type_name}) with it: {error}"
    return None
