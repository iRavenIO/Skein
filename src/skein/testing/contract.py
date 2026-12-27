"""contract_suite for driver implementations."""

from __future__ import annotations

import dataclasses
import inspect
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

import yaml

from skein.sdk.driver import Driver

SAMPLES: dict[Any, Any] = {str: "text", int: 1, float: 1.0, bool: True, bytes: b"data"}


def sample(hint: Any) -> Any:
    """A plain value of the annotated type, used to call a capability."""
    origin = get_origin(hint)
    if hint in SAMPLES:
        return SAMPLES[hint]
    if origin is Literal:
        return get_args(hint)[0]
    if origin in (list, tuple, set, frozenset):
        items = get_args(hint)
        value = [sample(items[0])] if items and items[0] is not Ellipsis else []
        return value if origin is list else origin(value)
    if origin is dict or hint is dict:
        return {}
    if origin in (Union, types.UnionType):
        return sample(next(arg for arg in get_args(hint) if arg is not type(None)))
    if hint is list:
        return []
    return None


def matches(value: Any, hint: Any) -> bool:
    """Whether a value has the annotated type, looking one level into containers."""
    if hint is Any or hint is inspect.Parameter.empty:
        return True
    if hint is None or hint is type(None):
        return value is None
    origin = get_origin(hint)
    if origin is Literal:
        return value in get_args(hint)
    if origin in (Union, types.UnionType):
        return any(matches(value, arg) for arg in get_args(hint))
    if origin is not None:
        if not isinstance(value, origin):
            return False
        args = get_args(hint)
        if origin is list and args:
            return all(matches(item, args[0]) for item in value)
        if origin is dict and len(args) == 2:
            return all(matches(k, args[0]) and matches(v, args[1]) for k, v in value.items())
        return True
    if hint is float:
        return isinstance(value, int | float) and not isinstance(value, bool)
    if hint is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, hint) if isinstance(hint, type) else True


def contract_suite(
    Contract: type[Driver],
    make: Callable[[], Driver],
    samples: dict[str, dict[str, Any]] | str | Path | None = None,
) -> type:
    """A test class that every implementation of `Contract` must pass. `samples` gives values
    per capability and parameter, for a contract whose `precheck` refuses the made-up ones:
    `{"structured": {"schema": {...}}}`, or the path of a fixture that has them under
    `samples`."""
    contract = Contract.contract_class()
    definition = Contract.contract()
    if isinstance(samples, str | Path):
        found = yaml.safe_load(Path(samples).read_text(encoding="utf-8")).get("samples")
    else:
        found = samples
    given: dict[str, dict[str, Any]] = found or {}
    if not all(isinstance(values, dict) for values in given.values()):
        raise ValueError("samples maps a capability to a mapping of its parameters")
    for name in given.keys() - {capability.name for capability in definition.capabilities}:
        raise ValueError(f"{definition.name} has no capability {name!r}")

    def test_implements_the_contract(self: Any) -> None:
        driver = make()
        assert isinstance(driver, Driver), f"{driver!r} is not a Driver"
        assert type(driver).implements(Contract), (
            f"{type(driver).__name__} does not implement {definition.name}"
        )

    attributes: dict[str, Any] = {"test_implements_the_contract": test_implements_the_contract}

    def capability_test(name: str) -> Callable[[Any], None]:
        method = getattr(contract, name)
        hints = get_type_hints(method)
        parameters = [p for p in inspect.signature(method).parameters if p != "self"]
        chosen = given.get(name, {})
        for unknown in chosen.keys() - set(parameters):
            raise ValueError(f"{definition.name}.{name} has no parameter {unknown!r}")

        def test(self: Any) -> None:
            driver = make()
            found = getattr(driver, name, None)
            assert callable(found), f"{type(driver).__name__} has no capability {name}"
            arguments = {p: sample(hints.get(p, str)) for p in parameters} | chosen
            value = found(**arguments)
            returns = hints.get("return", Any)
            if dataclasses.is_dataclass(returns) and isinstance(returns, type):
                assert isinstance(value, returns), f"{name} returned {value!r}, not {returns}"
            else:
                assert matches(value, returns), f"{name} returned {value!r}, not {returns}"

        test.__name__ = f"test_{name}"
        return test

    for capability in definition.capabilities:
        attributes[f"test_{capability.name}"] = capability_test(capability.name)
    return type(f"Test{contract.__name__}Contract", (), attributes)
