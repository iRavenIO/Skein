"""Convert model dataclasses to and from JSON-compatible data."""

from __future__ import annotations

import dataclasses
import types
import typing
from datetime import datetime, timedelta
from pathlib import PurePath
from typing import Any, TypeVar

T = TypeVar("T")

_hints_cache: dict[type, dict[str, Any]] = {}


def _hints(cls: type) -> dict[str, Any]:
    if cls not in _hints_cache:
        _hints_cache[cls] = typing.get_type_hints(cls)
    return _hints_cache[cls]


def _is_union(hint: Any) -> bool:
    return typing.get_origin(hint) in (typing.Union, types.UnionType)


def _dataclass_members(hint: Any) -> list[type]:
    return [a for a in typing.get_args(hint) if isinstance(a, type) and dataclasses.is_dataclass(a)]


def to_json(obj: Any) -> Any:
    """Return JSON-compatible data for a model object. A field with the metadata
    `omit_default` is left out while it has its default, so that a plan which does not use a
    newer field keeps the hash it had before that field."""
    return _dump(obj, type(obj))


def from_json(cls: type[T], data: Any) -> T:
    """Build an object of type `cls` from data written by `to_json`."""
    result: T = _load(data, cls)
    return result


def _default(field: dataclasses.Field[Any]) -> Any:
    if field.default_factory is not dataclasses.MISSING:
        return field.default_factory()
    return field.default


def _dump(value: Any, hint: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, PurePath):
        return str(value)
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, datetime):
        return value.isoformat()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        hints = _hints(type(value))
        out: dict[str, Any] = {}
        if _is_union(hint) and len(_dataclass_members(hint)) > 1:
            out["type"] = type(value).__name__
        for f in dataclasses.fields(value):
            if f.metadata.get("omit_default") and getattr(value, f.name) == _default(f):
                continue
            out[f.name] = _dump(getattr(value, f.name), hints[f.name])
        return out
    if isinstance(value, dict):
        vh = _item_hint(hint, 1)
        return {str(k): _dump(v, vh) for k, v in value.items()}
    if isinstance(value, tuple | list | set | frozenset):
        ih = _item_hint(hint, 0)
        items = sorted(value) if isinstance(value, set | frozenset) else value
        return [_dump(v, ih) for v in items]
    raise TypeError(f"cannot convert {type(value).__name__} to JSON")


def _item_hint(hint: Any, index: int) -> Any:
    if _is_union(hint):
        for arg in typing.get_args(hint):
            if typing.get_origin(arg) is not None:
                return _item_hint(arg, index)
        return Any
    args = typing.get_args(hint)
    return args[index] if len(args) > index else Any


def _load(data: Any, hint: Any) -> Any:
    if hint is Any or hint is object:
        return data
    if _is_union(hint):
        return _load_union(data, hint)
    if hint is type(None):
        return None
    origin = typing.get_origin(hint)
    if hint is timedelta:
        return timedelta(seconds=data)
    if hint is datetime:
        return datetime.fromisoformat(data)
    if dataclasses.is_dataclass(hint) and isinstance(hint, type):
        hints = _hints(hint)
        kwargs = {
            f.name: _load(data[f.name], hints[f.name])
            for f in dataclasses.fields(hint)
            if f.name in data
        }
        return hint(**kwargs)
    if origin is tuple:
        args = typing.get_args(hint)
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_load(v, args[0]) for v in data)
        return tuple(_load(v, a) for v, a in zip(data, args, strict=True))
    if origin is list:
        return [_load(v, _item_hint(hint, 0)) for v in data]
    if origin in (set, frozenset):
        return origin(_load(v, _item_hint(hint, 0)) for v in data)
    if origin is dict:
        kh = _item_hint(hint, 0)
        vh = _item_hint(hint, 1)
        return {(int(k) if kh is int else k): _load(v, vh) for k, v in data.items()}
    if origin is typing.Literal:
        return data
    if hint is float and isinstance(data, int) and not isinstance(data, bool):
        return float(data)
    return data


def _load_union(data: Any, hint: Any) -> Any:
    args = typing.get_args(hint)
    if data is None:
        return None
    members = _dataclass_members(hint)
    if isinstance(data, dict) and members:
        if len(members) == 1:
            return _load(data, members[0])
        name = data.get("type")
        for cls in members:
            if cls.__name__ == name:
                return _load({k: v for k, v in data.items() if k != "type"}, cls)
        raise ValueError(f"unknown type {name!r} for {hint}")
    for arg in args:
        if arg is timedelta and isinstance(data, int | float) and not isinstance(data, bool):
            return timedelta(seconds=data)
        if arg is datetime and isinstance(data, str):
            return datetime.fromisoformat(data)
        origin = typing.get_origin(arg)
        if origin in (tuple, list, dict) and isinstance(data, list | dict):
            return _load(data, arg)
    return data
