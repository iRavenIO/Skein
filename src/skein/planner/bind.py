"""Bind parameters to literals and references."""

import re
from datetime import timedelta

from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.definitions import StepDef
from skein.model.feature import Line, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.sdk.patterns import compile_pattern, convert_literal
from skein.sdk.step import File


def scenario_ref(name: str) -> str:
    """The reference name of a call: the scenario name in snake_case."""
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"\W+", "_", name).strip("_").lower()


def bind_line(line: Line, step: StepDef | None) -> BoundLine | list[Problem]:
    if line.control is not None:
        ref = None
        control_params: dict[str, Binding] = {}
        if isinstance(line.control, Run):
            ref = line.sublines.as_name or scenario_ref(line.control.target)
        elif isinstance(line.control, Return):
            control_params["value"] = line.control.value
        return BoundLine(line, None, control_params, ref_name=ref)
    if step is None or step.kind != line.kind:
        return [
            Problem(
                "P003",
                "the line needs a matching step",
                line.location,
                "Match the line before binding it.",
            )
        ]
    compiled = compile_pattern(step.pattern)
    arguments = compiled.match(line.text)
    if arguments is None:
        return [
            Problem(
                "P003",
                f"the line does not match {step.pattern!r}",
                line.location,
                "Use the step's pattern.",
            )
        ]
    params: dict[str, Binding] = {}
    problems: list[Problem] = []
    for param in compiled.params:
        raw = arguments[param.name]
        if isinstance(raw, (Reference, Template)):
            params[param.name] = raw
            continue
        try:
            value = convert_literal(raw, param.type)
        except ValueError as error:
            problems.append(
                Problem(
                    "P004",
                    f"parameter {param.name}: {error}",
                    line.location,
                    f"Use a {param.type} literal or a reference of that type.",
                )
            )
            continue
        if isinstance(value, File):
            value = str(value.path)
        elif isinstance(value, timedelta):
            value = value.total_seconds()
        params[param.name] = Literal(value)
    if problems:
        return problems
    if line.sublines.doc_string is not None:
        params["text"] = Literal(line.sublines.doc_string)
    if line.sublines.table is not None:
        params["table"] = line.sublines.table
    return BoundLine(line, step.id, params, line.sublines.as_name or step.name)
