"""The run store of a project: the plugin of its URL's scheme, and the settings that the plugin
gets (docs/18 · Store packages)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from skein.env.masking import Masker
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import with_secrets
from skein.model.stores import RemoteRoot, StoreError
from skein.registry import Registry
from skein.registry.settings import resolve_binding
from skein.registry.variables import secret_variables
from skein.sdk.guard import open_guarded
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
        settings = with_secrets(self.settings, self.secret_env, environ)
        return open_guarded(plugin, self.url, settings, mask)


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
