"""contract_suite for driver implementations."""

from __future__ import annotations

import dataclasses
import inspect
import types
from collections.abc import Callable
from typing import Any, Union, get_args, get_origin, get_type_hints

from skein.sdk.driver import Driver

SAMPLES: dict[Any, Any] = {str: "text", int: 1, float: 1.0, bool: True, bytes: b"data"}


def sample(hint: Any) -> Any:
    """A plain value of the annotated type, used to call a capability."""
    origin = get_origin(hint)
    if hint in SAMPLES:
        return SAMPLES[hint]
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


def contract_suite(Contract: type[Driver], make: Callable[[], Driver]) -> type:
    """A test class that every implementation of `Contract` must pass."""
    contract = Contract.contract_class()
    definition = Contract.contract()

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

        def test(self: Any) -> None:
            driver = make()
            found = getattr(driver, name, None)
            assert callable(found), f"{type(driver).__name__} has no capability {name}"
            arguments = {p: sample(hints.get(p, str)) for p in parameters}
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
