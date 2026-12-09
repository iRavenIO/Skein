"""Settings, setting() and settings_defs(): a driver's typed settings (docs/17)."""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import sys
import types
import typing
from typing import Any, dataclass_transform

from skein.model.settings import GROUP, SETTING_TYPES, SettingDef

MISSING: Any = dataclasses.MISSING
_META = "skein"

_SIMPLE: dict[Any, str] = {
    str: "str",
    int: "int",
    float: "float",
    bool: "bool",
    list[str]: "list[str]",
    dict[str, str]: "dict[str, str]",
}


def setting(default: Any = MISSING, *, secret: bool = False, doc: str = "") -> Any:
    """A field of a `Settings` class. Without a default the setting is required."""
    metadata = {_META: {"secret": secret, "doc": doc}}
    if default is MISSING:
        return dataclasses.field(metadata=metadata)
    if isinstance(default, list | dict):
        value = copy.deepcopy(default)
        return dataclasses.field(default_factory=lambda: copy.deepcopy(value), metadata=metadata)
    return dataclasses.field(default=default, metadata=metadata)


@dataclass_transform(kw_only_default=True, frozen_default=True, field_specifiers=(setting,))
class Settings:
    """Base class of a driver's `Config`: a frozen, keyword-only dataclass."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        _check_own_fields(cls)  # before `dataclass`, so our TypeError comes first on every Python
        dataclasses.dataclass(frozen=True, kw_only=True)(cls)
        with contextlib.suppress(NameError):  # a forward reference: checked when defs are read
            settings_defs(cls)  # check every field now, when the class is defined


def _own_annotations(cls: type) -> dict[str, Any]:
    """The annotations written in the class body, on every Python version.

    Python 3.14 evaluates annotations lazily: `__annotations__` is not in the class dict."""
    if sys.version_info >= (3, 14):
        import annotationlib

        return dict(annotationlib.get_annotations(cls, format=annotationlib.Format.FORWARDREF))
    return dict(cls.__dict__.get("__annotations__", {}))


def _check_own_fields(cls: type) -> None:
    """Raise `TypeError` for a bad field of this class (not its parents) before it is built."""
    try:
        hints: dict[str, Any] = typing.get_type_hints(cls)
    except NameError:  # a forward reference: the types are checked when defs are read
        hints = {}
    for name in _own_annotations(cls):
        raw = cls.__dict__.get(name, MISSING)
        where = f"{cls.__qualname__}.{name}"
        if isinstance(raw, list | dict):
            raise TypeError(
                f"{where}: a list or dict default must be given through setting(...) or "
                "default_factory"
            )
        kind = _type_name(cls, name, hints[name]) if name in hints else ""
        has_default = isinstance(raw, dataclasses.Field) and (
            raw.default is not MISSING or raw.default_factory is not MISSING
        )
        if raw is not MISSING and not isinstance(raw, dataclasses.Field):
            has_default = True
        meta = raw.metadata.get(_META, {}) if isinstance(raw, dataclasses.Field) else {}
        if meta.get("secret") and has_default:
            raise TypeError(f"{where}: a secret cannot have a default")
        if kind == GROUP and has_default:
            raise TypeError(
                f"{where}: a group takes its defaults from its own fields; remove the default"
            )


def _type_name(cls: type, name: str, hint: Any) -> str:
    optional = False
    if typing.get_origin(hint) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(hint) if a is not type(None)]
        if len(args) == 1 and len(typing.get_args(hint)) == 2:
            hint, optional = args[0], True
    if isinstance(hint, type) and issubclass(hint, Settings) and not optional:
        return GROUP
    found = next((text for known, text in _SIMPLE.items() if known == hint), None)
    if found is None or found not in SETTING_TYPES:
        raise TypeError(
            f"{cls.__qualname__}.{name}: type {hint!r} is not a setting type "
            f"({', '.join(SETTING_TYPES)}, any of these | None, or a Settings group)"
        )
    return f"{found} | None" if optional else found


def settings_defs(cls: type) -> tuple[SettingDef, ...]:
    """The `SettingDef` of every field of a `Settings` class, parent fields first."""
    hints = typing.get_type_hints(cls)
    defs: list[SettingDef] = []
    for field in dataclasses.fields(cls):
        meta = field.metadata.get(_META, {"secret": False, "doc": ""})
        secret, doc = bool(meta["secret"]), str(meta["doc"])
        kind = _type_name(cls, field.name, hints[field.name])
        has_default = (
            field.default is not dataclasses.MISSING
            or field.default_factory is not dataclasses.MISSING
        )
        if secret and has_default:
            raise TypeError(f"{cls.__qualname__}.{field.name}: a secret cannot have a default")
        if kind == GROUP:
            if has_default:
                raise TypeError(
                    f"{cls.__qualname__}.{field.name}: a group takes its defaults from its "
                    "own fields; remove the default"
                )
            children = settings_defs(hints[field.name])
            required = any(child.required for child in children)
            defs.append(SettingDef(field.name, GROUP, None, required, secret, doc, children))
            continue
        default: Any = None
        if field.default is not dataclasses.MISSING:
            default = field.default
        elif field.default_factory is not dataclasses.MISSING:
            default = field.default_factory()
        defs.append(SettingDef(field.name, kind, default, not has_default, secret, doc))
    return tuple(defs)


def build_settings(
    cls: type[Settings],
    values: dict[str, Any],
    secrets: dict[str, str] | None = None,
    where: str = "",
) -> Settings:
    """An instance of `cls` from resolved values and secret values (field path -> text).

    Raises `ValueError` naming the setting when one has no value."""
    merged = copy.deepcopy(values)
    for path, text in (secrets or {}).items():
        node = merged
        parts = path.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = text
    return _build(cls, merged, where)


def _build(cls: type[Settings], values: dict[str, Any], where: str) -> Settings:
    hints = typing.get_type_hints(cls)
    arguments: dict[str, Any] = {}
    for item in settings_defs(cls):
        name = f"{where}.{item.name}" if where else item.name
        if item.type == GROUP:
            child = values.get(item.name, {})
            arguments[item.name] = _build(hints[item.name], child, name)
        elif item.name in values:
            arguments[item.name] = values[item.name]
        elif item.required:
            raise ValueError(f"setting {name} has no value")
    return cls(**arguments)
