"""The URIs of one run: whether each is there, and its fingerprint, asked once (docs/19 ·
Remote storage). Core never reads the object itself."""

from __future__ import annotations

import warnings
from collections.abc import Mapping
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from skein.env.masking import Masker
from skein.model.plan import Problem
from skein.model.settings import with_secrets
from skein.registry import Registry
from skein.registry.settings import resolve_binding
from skein.sdk.sources import GROUP, Source

UNREADABLE = "P037"
UNKNOWN_SCHEME = "P038"


def scheme_of(uri: str) -> str:
    return uri.split("://", 1)[0].lower()


def load_source(scheme: str) -> tuple[Source | None, str]:
    """The plugin of a scheme, or None and why there is none. A plugin that cannot be used
    gives one warning."""
    found = [entry for entry in entry_points(group=GROUP) if entry.name == scheme]
    if not found:
        return None, "no installed package reads it"
    names = sorted(getattr(getattr(e, "dist", None), "name", None) or "a package" for e in found)
    if len(found) > 1:
        return None, _not_used(scheme, f"two or more packages register it: {', '.join(names)}")
    try:
        loaded = found[0].load()
        plugin = loaded() if isinstance(loaded, type) else loaded
    except Exception as error:
        return None, _not_used(scheme, f"{names[0]}: {type(error).__name__}: {error}")
    if not isinstance(plugin, Source):
        return None, _not_used(scheme, f"{names[0]}: it has no scheme, exists and fingerprint")
    return plugin, ""


def _not_used(scheme: str, reason: str) -> str:
    warnings.warn(f"the source plugin {scheme!r} is not used: {reason}", stacklevel=2)
    return reason


class Remote:
    """What the plugins say about the URIs of one run."""

    def __init__(
        self,
        registry: Registry,
        environ: Mapping[str, str],
        overrides: Mapping[str, Any] | None = None,
    ) -> None:
        self.registry, self.environ, self.overrides = registry, environ, overrides
        self.missing_secrets: list[Problem] = []  # also in the problems of `check`
        self.secrets: list[str] = []  # the values of the secret settings, to be masked
        self.fingerprints: dict[str, str] = {}
        self.paths: list[Path] = []  # the local files and folders the run is given
        self._plugins: dict[str, tuple[Source | None, str]] = {}
        self._settings: dict[str, tuple[dict[str, Any], list[Problem]]] = {}

    def binding(self, scheme: str) -> str:
        """The driver binding whose settings the plugin gets: `[sources.<scheme>] binding`,
        else the one named like the scheme."""
        return self.registry.config.sources.get(scheme, scheme)

    @property
    def schemes(self) -> tuple[str, ...]:
        """The schemes whose plugin was asked, or was about to be."""
        return tuple(self._settings)

    def check(self, uri: str) -> list[Problem]:
        """Why a line cannot read the object; none when it is there. Its fingerprint is
        kept in `fingerprints`."""
        if uri in self.fingerprints:
            return []
        scheme = scheme_of(uri)
        if scheme == "run":
            text = f"{uri} works only as the value of a run input"
            hint = "Read {input.<name>} here, and run with --input <name>=run://…"
            return [Problem(UNREADABLE, text, None, hint)]
        if self.binding(scheme) in self.registry.replaced:
            self.fingerprints[uri] = "fake"  # nothing real is asked when the driver is a fake
            return []
        if scheme not in self._plugins:
            self._plugins[scheme] = load_source(scheme)
        plugin, reason = self._plugins[scheme]
        if plugin is None:
            hint = "Install a package that registers this scheme in skein.sources."
            return [
                Problem(
                    UNKNOWN_SCHEME,
                    f"{uri}: the scheme {scheme}:// is not known; {reason}",
                    None,
                    hint,
                )
            ]
        settings, problems = self._settings_of(scheme)
        if problems:
            return problems
        try:
            if not plugin.exists(uri, settings):
                return [Problem(UNREADABLE, f"{uri} does not exist", None, "Check the address.")]
            self.fingerprints[uri] = str(plugin.fingerprint(uri, settings))
        except Exception as error:
            hint = f"Check the settings of the driver binding {self.binding(scheme)!r}."
            text = f"{uri} cannot be read: {type(error).__name__}: {error}"
            return [Problem(UNREADABLE, Masker(self.secrets).mask(text), None, hint)]
        return []

    def again(self, uri: str) -> str:
        """The fingerprint the URI has now. Raises `ValueError` when it cannot be read."""
        fresh = Remote(self.registry, self.environ, self.overrides)
        fresh.value(uri)
        return fresh.fingerprints[uri]

    def _settings_of(self, scheme: str) -> tuple[dict[str, Any], list[Problem]]:
        if scheme not in self._settings:
            name = self.binding(scheme)
            if name in self.registry.contracts:
                found = resolve_binding(self.registry, name, self.environ, self.overrides)
                self.missing_secrets += found.missing_secrets
                values = with_secrets(found.values, found.secret_env, self.environ)
                named = found.secret_env.values()
                self.secrets += [self.environ[name] for name in named if name in self.environ]
                self._settings[scheme] = values, list(found.problems)
            else:
                self._settings[scheme] = {}, []
        return self._settings[scheme]

    def value(self, uri: str) -> dict[str, Any]:
        """The file value of a job for the URI. Raises `ValueError` when it cannot be read."""
        problems = self.check(uri)
        if problems:
            raise ValueError("; ".join(f"{p.code} {p.message}" for p in problems))
        return {"$file": uri, "root": "uri", "fingerprint": self.fingerprints[uri]}
