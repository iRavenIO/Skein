"""Build a fake implementation of any driver contract."""

from __future__ import annotations

import copy
import inspect
import types
from collections.abc import Callable
from dataclasses import is_dataclass
from pathlib import Path
from typing import Any, Union, get_args, get_origin, get_type_hints

import yaml

from skein.sdk.driver import Driver, DriverError
from skein.sdk.schema_check import mismatch


def build_value(value: Any, hint: Any) -> Any:
    """`value` as the declared type `hint` wants it: a mapping becomes the dataclass, also
    inside a list, a tuple, a dict, an optional and another dataclass. A list becomes the
    declared tuple. Anything else is returned as it is."""
    origin = get_origin(hint)
    if isinstance(hint, type) and is_dataclass(hint) and isinstance(value, dict):
        fields = get_type_hints(hint)
        return hint(**{key: build_value(item, fields.get(key)) for key, item in value.items()})
    if origin is list and isinstance(value, list) and get_args(hint):
        return [build_value(item, get_args(hint)[0]) for item in value]
    if origin is tuple and isinstance(value, list | tuple):
        args = get_args(hint)
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(build_value(item, args[0]) for item in value)
        if len(args) == len(value):
            return tuple(build_value(item, arg) for item, arg in zip(value, args, strict=True))
    if origin is dict and isinstance(value, dict) and len(get_args(hint)) == 2:
        return {key: build_value(item, get_args(hint)[1]) for key, item in value.items()}
    if origin in (Union, types.UnionType):
        for arg in get_args(hint):
            if arg is not type(None):
                built = build_value(value, arg)
                if built is not value:
                    return built
    return value


def _check_answer(name: str, answer: Any, schema: Any) -> None:
    """The scripted answer, or the `data` of an answer that is a dataclass with such a
    field, must match the schema of the call, as the provider's answer would."""
    value = getattr(answer, "data", answer) if is_dataclass(answer) else answer
    found = mismatch(value, schema)
    if found is not None:
        message = f"the fake answer for {name} does not match its schema: {found}"
        raise DriverError(message, kind="invalid_request")


def fake(
    Contract: type[Driver],
    answers: dict[str, Any] | None = None,
    from_yaml: str | Path | None = None,
) -> Driver:
    if answers is not None and from_yaml is not None:
        raise ValueError("pass answers or from_yaml, not both")
    if from_yaml is not None:
        data = yaml.safe_load(Path(from_yaml).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
            raise ValueError("a fake YAML file must contain an answers mapping")
        answers = data["answers"]
    script = copy.deepcopy(answers or {})
    contract = Contract.contract_class()
    definition = Contract.contract()
    unknown = script.keys() - {cap.name for cap in definition.capabilities}
    if unknown:
        raise ValueError(f"unknown fake capabilities: {', '.join(sorted(unknown))}")
    counts: dict[str, int] = {}
    attrs: dict[str, Any] = {"scripted": True}

    def build(name: str) -> Callable[..., Any]:
        method = getattr(contract, name)
        signature = inspect.signature(method)
        returns = get_type_hints(method).get("return")
        schema_name = getattr(method, "_skein_answer_schema", None)

        def answer(self: Driver, *args: Any, **kwargs: Any) -> Any:
            bound = signature.bind(self, *args, **kwargs)
            bound.apply_defaults()
            params = {key: value for key, value in bound.arguments.items() if key != "self"}
            self.calls.append((name, copy.deepcopy(params)))
            if self.store is not None:
                self.store.record_call(name, params)
            if name not in script:
                raise DriverError(f"no fake answer for {name}")
            value = script[name]
            if isinstance(value, dict) and "$sequence" in value:
                sequence = value["$sequence"]
                if not isinstance(sequence, list) or not sequence:
                    raise DriverError(f"fake sequence for {name} must be a nonempty list")
                # A driver object lives for one job; the run's driver store keeps the
                # position, so a sequence continues across jobs and processes.
                if self.store is not None:
                    index = self.store.get(f"$sequence:{name}") or 0
                    self.store.put(f"$sequence:{name}", index + 1)
                else:
                    index = counts.get(name, 0)
                    counts[name] = index + 1
                value = sequence[min(index, len(sequence) - 1)]
            if isinstance(value, dict) and "$raise" in value:
                raise DriverError(str(value["$raise"]))
            answered = build_value(copy.deepcopy(value), returns)
            if schema_name is not None:
                _check_answer(name, answered, params.get(schema_name))
            return answered

        answer.__name__ = name
        answer.__dict__["__signature__"] = signature
        return answer

    for cap in definition.capabilities:
        attrs[cap.name] = build(cap.name)
    fake_class: type[Driver] = type(f"Fake{Contract.__name__}", (Contract,), attrs)
    instance = fake_class()
    instance.calls = []
    return instance
