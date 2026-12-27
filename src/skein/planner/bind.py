"""Bind parameters to literals and references."""

import re
from collections.abc import Mapping
from datetime import timedelta

from skein.language.references import doc_string_parts
from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.definitions import StepDef
from skein.model.feature import RETURNED, Line, Return, Run
from skein.model.plan import BoundLine, Problem
from skein.planner.match import KINDS_OF
from skein.sdk.patterns import compile_pattern, convert_literal
from skein.sdk.step import File


def scenario_ref(name: str) -> str:
    """The reference name of a call: the scenario name in snake_case."""
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"\W+", "_", name).strip("_").lower()


def natural_key(step: StepDef, params: Mapping[str, Binding]) -> Binding | None:
    """The value of a bare `ONCE`: the `once` template of the step with the parameters of the
    line, or None when the step has none."""
    if not step.once:
        return None
    alone = re.fullmatch(r"\{(\w+)\}", step.once)
    if alone is not None:
        return params.get(alone[1], Literal(None))
    parts: list[str | Reference] = []
    for number, text in enumerate(re.split(r"\{(\w+)\}", step.once)):
        value = params.get(text) if number % 2 else Literal(text)
        if isinstance(value, Template):
            parts += value.parts
        elif isinstance(value, Reference):
            parts.append(value)
        elif isinstance(value, Literal):
            parts.append("" if value.value is None else str(value.value))
    return Template(tuple(part for part in parts if part != ""))


def bind_line(line: Line, step: StepDef | None) -> BoundLine | list[Problem]:
    if line.control is not None:
        ref = None
        control_params: dict[str, Binding] = {}
        if isinstance(line.control, Run):
            ref = line.sublines.as_name or scenario_ref(line.control.target)
        elif isinstance(line.control, Return):
            if line.control.value is not None:
                control_params["value"] = line.control.value
            for name, reference in line.control.named:
                control_params[RETURNED + name] = reference
        return BoundLine(line, None, control_params, ref_name=ref)
    if step is None or step.kind not in KINDS_OF.get(line.kind, (line.kind,)):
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
        parts = doc_string_parts(line.sublines.doc_string)
        plain = "".join(part for part in parts if isinstance(part, str))
        holds = any(isinstance(part, Reference) for part in parts)
        params["text"] = Template(parts) if holds else Literal(plain)
    if line.sublines.table is not None:
        params["table"] = line.sublines.table
    once: Binding | None = None
    if line.sublines.once is not None:
        once = line.sublines.once.reference or natural_key(step, params)
    return BoundLine(line, step.id, params, line.sublines.as_name or step.name, once=once)
