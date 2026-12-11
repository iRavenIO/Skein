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


def build_value(value: Any, hint: Any) -> Any:
    """`value` as the declared type `hint` wants it: a mapping becomes the dataclass, also
    inside a list, a dict, an optional and another dataclass. Anything else is
    returned as it is."""
    origin = get_origin(hint)
    if isinstance(hint, type) and is_dataclass(hint) and isinstance(value, dict):
        fields = get_type_hints(hint)
        return hint(**{key: build_value(item, fields.get(key)) for key, item in value.items()})
    if origin is list and isinstance(value, list) and get_args(hint):
        return [build_value(item, get_args(hint)[0]) for item in value]
    if origin is dict and isinstance(value, dict) and len(get_args(hint)) == 2:
        return {key: build_value(item, get_args(hint)[1]) for key, item in value.items()}
    if origin in (Union, types.UnionType):
        for arg in get_args(hint):
            if arg is not type(None):
                built = build_value(value, arg)
                if built is not value:
                    return built
    return value


def fake(
    Contract: type[Driver],
    answers: dict[str, Any] | None = None,
    from_yaml: str | Path | None = None,
) -> Driver:
    if answers is not None and from_yaml is not None:
        raise ValueError("pass answers or from_yaml, not both")
    if from_yaml is not None:
        data = yaml.safe_load(Path(from_yaml).read_text())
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
    attrs: dict[str, Any] = {}

    def build(name: str) -> Callable[..., Any]:
        method = getattr(contract, name)
        signature = inspect.signature(method)
        returns = get_type_hints(method).get("return")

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
            return build_value(copy.deepcopy(value), returns)

        return answer

    for cap in definition.capabilities:
        attrs[cap.name] = build(cap.name)
    fake_class: type[Driver] = type(f"Fake{Contract.__name__}", (Contract,), attrs)
    instance = fake_class()
    instance.calls = []
    return instance
