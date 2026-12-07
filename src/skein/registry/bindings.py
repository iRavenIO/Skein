"""Driver bindings from skein.toml."""

from collections.abc import Callable
from pathlib import Path

from skein.env.config import DriverBinding
from skein.sdk.driver import Driver
from skein.sdk.fakes import fake
from skein.sdk.loading import load_symbol


def resolve_driver(binding: DriverBinding, root: str | Path) -> type[Driver] | Callable[[], Driver]:
    identifier = binding.contract if binding.use.startswith("fake:") else binding.use
    if not identifier:
        raise ValueError("a fake driver needs a contract")
    contract = load_symbol(identifier, root)
    if not isinstance(contract, type) or not issubclass(contract, Driver):
        raise TypeError(f"{identifier} is not a Driver class")
    if not binding.use.startswith("fake:"):
        return contract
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
