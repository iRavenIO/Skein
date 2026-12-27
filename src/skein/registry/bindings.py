"""Driver bindings from skein.toml."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from skein.env.config import DriverBinding
from skein.sdk.driver import Driver
from skein.sdk.fakes import fake
from skein.sdk.loading import load_symbol


def replace_use(binding: DriverBinding, use: str) -> DriverBinding:
    """The binding with another `use` for one run (`--driver`). A fake without a `contract`
    takes the class the replaced `use` names."""
    if not use.startswith("fake:"):
        return replace(binding, use=use)
    named = None if binding.use.startswith("fake:") else binding.use
    return replace(binding, use=use, contract=binding.contract or named, replaced=True)


def resolve_driver(binding: DriverBinding, root: str | Path) -> type[Driver] | Callable[[], Driver]:
    identifier = binding.contract if binding.use.startswith("fake:") else binding.use
    if not identifier:
        raise ValueError("a fake driver needs a contract")
    contract = load_symbol(identifier, root)
    if not isinstance(contract, type) or not issubclass(contract, Driver):
        raise TypeError(f"{identifier} is not a Driver class")
    if not binding.use.startswith("fake:"):
        return contract
    contract = contract.contract_class()  # not an implementation, whose __init__ may do work
    path = Path(root) / binding.use.removeprefix("fake:")
    if not path.is_file():
        raise ValueError(f"fake answer file does not exist: {path}")
    return lambda: fake(contract, from_yaml=path)


def driver_contract(binding: DriverBinding, root: str | Path) -> type[Driver]:
    identifier = binding.contract if binding.use.startswith("fake:") else binding.use
    value = load_symbol(identifier or "", root)
    if not isinstance(value, type) or not issubclass(value, Driver):
        raise TypeError("the binding must name a Driver class")
    return value.contract_class()
