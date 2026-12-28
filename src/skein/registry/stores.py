"""The run store of a project: the plugin of its URL's scheme, and the settings that the plugin
gets (docs/18 · Store packages)."""

from __future__ import annotations

import builtins
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from skein.env.masking import Masker
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import with_secrets
from skein.model.stores import RemoteRoot, StoreError
from skein.registry import Registry
from skein.registry.settings import resolve_binding
from skein.registry.variables import secret_variables
from skein.sdk.stores import load_store, scheme_of


@dataclass(frozen=True)
class StoreAccess:
    """How a store is opened. `settings` holds no secret: `secret_env` names, for the path of
    each secret setting, the variable that has its value. `held` names every variable of the
    binding that holds a secret, those that its contract declares too."""

    url: str
    settings: dict[str, Any] = field(default_factory=dict)
    secret_env: dict[str, str] = field(default_factory=dict)
    problems: tuple[Problem, ...] = ()
    held: tuple[str, ...] = ()

    def secrets(self, environ: Mapping[str, str]) -> list[str]:
        """The secret values, to be masked."""
        names = dict.fromkeys([*self.secret_env.values(), *self.held])
        return [environ[name] for name in names if name in environ]

    def open(self, environ: Mapping[str, str]) -> RemoteRoot:
        """The opened store. `StoreError` when there is no plugin or the plugin fails, also
        for every later request, with a text without the secrets."""
        plugin, reason = load_store(scheme_of(self.url))
        if plugin is None:
            raise StoreError(f"{self.url} cannot be opened: {reason}")
        mask = Masker(self.secrets(environ)).mask
        try:
            root = plugin.open(self.url, with_secrets(self.settings, self.secret_env, environ))
        except Exception as error:
            failed = _failed(error, mask, f"{self.url} cannot be opened: ")
            if failed is error:
                raise
            raise failed from error
        return _Root(root, mask)


def _failed(error: Exception, mask: Callable[[str], str], what: str = "") -> StoreError:
    """What a plugin raised, as the `StoreError` to raise from it."""
    if isinstance(error, StoreError):
        return error if mask(str(error)) == str(error) else StoreError(mask(str(error)))
    place = traceback.extract_tb(error.__traceback__)[-1]
    said = f"{type(error).__name__}: {mask(str(error))} (at {place.filename}:{place.lineno})"
    return StoreError(what + said)


class _Root:
    """The store of a plugin, whose requests raise nothing but `StoreError`, and `KeyError`
    for an object that is not there. Whatever else the plugin has is passed on too."""

    def __init__(self, root: RemoteRoot, mask: Callable[[str], str]) -> None:
        self._root, self._mask = root, mask

    @property
    def conditional(self) -> bool:
        return self._root.conditional

    @conditional.setter
    def conditional(self, value: bool) -> None:
        self._root.conditional = value

    def _ask(self, request: Callable[..., Any], *args: Any, **named: Any) -> Any:
        try:
            return request(*args, **named)
        except Exception as error:
            failed = _failed(error, self._mask)
            if failed is error:
                raise
            raise failed from error

    def _fetch(self, request: Callable[..., Any], *args: Any) -> Any:
        """`get` and `download`: `KeyError` says that there is no object."""
        try:
            return request(*args)
        except KeyError:
            raise
        except Exception as error:
            failed = _failed(error, self._mask)
            if failed is error:
                raise
            raise failed from error

    def get(self, key: str) -> bytes:
        found: bytes = self._fetch(self._root.get, key)
        return found

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        written: bool = self._ask(self._root.put, key, data, if_absent=if_absent)
        return written

    def list(self, prefix: str) -> builtins.list[str]:
        keys: builtins.list[str] = self._ask(self._root.list, prefix)
        return keys

    def delete(self, key: str) -> None:
        self._ask(self._root.delete, key)

    def download(self, key: str, to: Path) -> None:
        self._fetch(self._root.download, key, to)

    def upload(self, path: Path, key: str) -> None:
        self._ask(self._root.upload, path, key)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        found = getattr(self._root, name)
        return partial(self._ask, found) if callable(found) else found


def store_access(
    registry: Registry,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
    url: str | None = None,
) -> StoreAccess:
    """The store of the project and the settings of the binding that `[store] binding` names,
    else of the binding with the name of the scheme, when there is one."""
    config = registry.config
    where = url or config.store_url
    name = config.store_binding or scheme_of(where)
    if name not in config.drivers:
        if config.store_binding is None:
            return StoreAccess(where)
        problem = Problem(
            "C002",
            f"store.binding names an unknown driver binding {name!r}",
            Location(str(registry.root / "skein.toml"), 1),
            "Name a table [drivers.<name>], or remove the setting.",
        )
        return StoreAccess(where, problems=(problem,))
    found = resolve_binding(registry, name, environ, overrides)
    contract, env_map = registry.contracts.get(name), config.drivers[name].env_map
    held = secret_variables(found, contract.env if contract is not None else ())
    held += [env_map[variable] for variable in held if variable in env_map]
    return StoreAccess(where, found.values, found.secret_env, found.problems, tuple(held))
