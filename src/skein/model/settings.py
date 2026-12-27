"""SettingDef, the schema of one setting, and the LogSink protocol (docs/17)."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from skein.model.serialize import from_json, to_json

# The type names a setting may have; each but `group` may end in " | None".
SETTING_TYPES = (
    "str", "int", "float", "bool", "list[str]", "dict[str, str]", "dict", "list[dict]",
)  # fmt: skip
GROUP = "group"


@dataclass(frozen=True)
class SettingDef:
    """One field of a driver's or a service's `Config`.

    `type` is a name from `SETTING_TYPES`, optionally followed by `" | None"`, or `"group"`
    for a nested `Settings` class whose fields are in `children`. `default` is JSON and is
    `None` when the setting is required.
    """

    name: str
    type: str
    default: Any = None
    required: bool = False
    secret: bool = False
    doc: str = ""
    children: tuple[SettingDef, ...] = ()
    variables: bool = False  # its values name variables of the environment (docs/17)

    @property
    def optional(self) -> bool:
        """Whether `None` is a valid value."""
        return self.type.endswith(" | None")

    @property
    def base_type(self) -> str:
        return self.type.removesuffix(" | None")

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = to_json(self)
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> SettingDef:
        return from_json(cls, data)


def leaves(
    defs: tuple[SettingDef, ...], prefix: tuple[str, ...] = ()
) -> list[tuple[tuple[str, ...], SettingDef]]:
    """Every non-group setting with its field path, in declaration order."""
    found: list[tuple[tuple[str, ...], SettingDef]] = []
    for item in defs:
        path = (*prefix, item.name)
        if item.type == GROUP:
            found.extend(leaves(item.children, path))
        else:
            found.append((path, item))
    return found


# The settings every driver binding has, without its `Config` declaring them (docs/08).
CALL_SETTINGS = (
    SettingDef("call_retries", "int", 3, doc="How often one call is tried; 1 turns retries off."),
    SettingDef("call_retry_max_wait_s", "float", 60.0, doc="The longest wait between two tries."),
    SettingDef("max_concurrent", "int", 0, doc="How many calls run at a time; 0 is no limit."),
    SettingDef(
        "capture", "str", "meta", doc="What a tracer gets of a call: meta, or full with content."
    ),
)
CAPTURES = ("meta", "full")


def with_call_settings(defs: tuple[SettingDef, ...]) -> tuple[SettingDef, ...]:
    """A driver's own settings and those of `CALL_SETTINGS` it does not declare itself."""
    own = {item.name for item in defs}
    return (*defs, *(item for item in CALL_SETTINGS if item.name not in own))


def with_secrets(
    values: Mapping[str, Any], secret_env: Mapping[str, str], environ: Mapping[str, str]
) -> dict[str, Any]:
    """Nested settings with each secret in its place, read from the variable that holds it. One
    that is not set is left out."""
    found = copy.deepcopy(dict(values))
    for path, variable in secret_env.items():
        if variable not in environ:
            continue
        *groups, last = path.split(".")
        group = found
        for part in groups:
            group = group.setdefault(part, {})
        group[last] = environ[variable]
    return found


class LogSink(Protocol):
    """Where the run log goes: `jsonl` by default, or a `module:Class` (docs/17)."""

    def __init__(self, path: Path, settings: Any) -> None: ...

    def write(self, record: dict[str, Any]) -> None: ...

    def close(self) -> None: ...
