"""The variables of the environment that the settings of a binding or a service name (docs/17 ·
Variables of a binding)."""

from __future__ import annotations

import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import replace
from typing import Any

from skein.env.settings import Resolved
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import SettingDef, leaves

_ENTRY = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(:secret)?")


def secret_variables(found: Resolved, declared: Iterable[str]) -> list[str]:
    """The variables of a binding that hold a secret, for the masker of its job and of its probe:
    those of its secret settings, those `declared` by its contract and those its settings name."""
    contract = (entry.removesuffix(":secret") for entry in declared if entry.endswith(":secret"))
    named = (name for name, secret in found.variables.items() if secret)
    return list(dict.fromkeys([*found.secret_env.values(), *contract, *named]))


def with_variables(
    found: Resolved,
    address: str,
    defs: tuple[SettingDef, ...],
    environ: Mapping[str, str],
    env_defaults: Container[str],
    files: Mapping[str, str],
) -> Resolved:
    """The settings with the variables that those with `variables=True` name, and whether each
    is a secret; what is wrong with them; and the secrets among them that are not set. `files`:
    the file to correct for a source of a setting; "" is the usual one."""
    named: dict[str, bool] = {}
    problems: list[Problem] = []
    absent: list[Problem] = []
    for path, item in leaves(defs):
        if not item.variables:
            continue
        setting = ".".join((address, *path))
        at = Location(files.get(found.sources.get(".".join(path), ""), files[""]), 1)
        value: Any = found.values
        for part in path:
            value = value.get(part) if isinstance(value, dict) else None
        own: dict[str, bool] = {}
        for entry in value or ():
            match = _ENTRY.fullmatch(entry)
            if match is None:
                hint = "Write each entry as NAME or NAME:secret."
                text = f"{setting}: {entry!r} is not the name of a variable"
                problems.append(Problem("C005", text, at, hint))
                continue
            own[match[1]] = own.get(match[1], False) or match[2] is not None
        for name, secret in own.items():
            if secret and name in env_defaults:
                text = f"secret {name} of {setting} has a default in [env] of skein.toml"
                hint = (
                    f"Remove {name} from [env]; export it or put it in the file given with --env."
                )
                problems.append(Problem("P027", text, at, hint))
            elif name not in environ:
                text = f"environment variable {name}, which {setting} names, is not set"
                hint = f"Export {name}, put it in the file given with --env, or remove the entry."
                (absent if secret else problems).append(Problem("P017", text, at, hint))
            named[name] = named.get(name, False) or secret
    return replace(
        found,
        problems=(*found.problems, *problems, *absent),
        missing_secrets=(*found.missing_secrets, *absent),
        variables=named,
    )
