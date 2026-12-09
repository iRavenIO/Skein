"""SettingDef, the schema of one setting, and the LogSink protocol (docs/17)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from skein.model.serialize import from_json, to_json

# The type names a setting may have; each but `group` may end in " | None".
SETTING_TYPES = ("str", "int", "float", "bool", "list[str]", "dict[str, str]")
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


class LogSink(Protocol):
    """Where the run log goes: `jsonl` by default, or a `module:Class` (docs/17)."""

    def __init__(self, path: Path, settings: Any) -> None: ...

    def write(self, record: dict[str, Any]) -> None: ...

    def close(self) -> None: ...
