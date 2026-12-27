"""Resolve settings: the YAML file, then the environment, then the default (docs/17)."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import GROUP, SettingDef, leaves

SettingSource = str  # file, env, default, missing, or `from <binding>` (`extends`)
_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}


@dataclass(frozen=True)
class Resolved:
    """The settings of one address.

    `values` holds every non-secret value as nested JSON (groups are objects);
    `secret_env` maps the field path of each secret to the variable that holds it;
    `sources` maps every field path (dotted) to where its value came from;
    `variables` maps each variable a binding names (`setting(variables=True)`) to whether
    it is a secret.
    """

    values: dict[str, Any] = field(default_factory=dict)
    secret_env: dict[str, str] = field(default_factory=dict)
    sources: dict[str, SettingSource] = field(default_factory=dict)
    problems: tuple[Problem, ...] = ()
    missing_secrets: tuple[Problem, ...] = ()  # those of `problems` that are such a secret
    variables: dict[str, bool] = field(default_factory=dict)
    # Like `secret_env`, for the required secrets that this environment does not have.
    unset_env: dict[str, str] = field(default_factory=dict)
    # For each optional secret without a value here: the variables that could hold it, the own
    # one first. An executor instance may have one of them.
    optional_env: dict[str, tuple[str, ...]] = field(default_factory=dict)


PROJECT = "config"  # the address of the project's own settings


@dataclass(frozen=True)
class Base:
    """A lower layer of settings: its name for people, what it holds, and its address when
    the environment can fill it."""

    name: str
    resolved: Resolved
    address: str = ""


def env_name(address: str) -> str:
    """`drivers.gitlab-public.token` -> `SKEIN_DRIVERS__GITLAB_PUBLIC__TOKEN`."""
    return "SKEIN_" + address.upper().replace(".", "__").replace("-", "_")


def settings_file(address: str, config_dir: str | Path) -> Path:
    """`drivers.model` -> `<config dir>/drivers/model.yaml`; the project's own settings are
    in `<config dir>/project.yaml`."""
    if address == PROJECT:
        return Path(config_dir) / "project.yaml"
    return Path(config_dir).joinpath(*address.split(".")).with_suffix(".yaml")


class _File:
    """The YAML file of one address, its data and the line of each key."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = {}
        self.lines: dict[tuple[str, ...], int] = {}
        self.problem: Problem | None = None
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError) as error:
            self.problem = self._unreadable(f"cannot read it: {error}", 1)
            return
        try:
            data = yaml.safe_load(text)
            node = yaml.compose(text)
        except yaml.YAMLError as error:
            mark = getattr(error, "problem_mark", None)
            line = mark.line + 1 if mark is not None else 1
            self.problem = self._unreadable(f"it is not valid YAML: {error}", line)
            return
        if data is None:
            return
        if not isinstance(data, dict):
            self.problem = self._unreadable("it is not a mapping of setting names to values", 1)
            return
        self.data = data
        self._index(node, ())

    def _unreadable(self, message: str, line: int) -> Problem:
        return Problem(
            "C007",
            f"{self.path.name}: {message}",
            Location(str(self.path), line),
            "Write the file as a YAML mapping of setting names to values.",
        )

    def _index(self, node: yaml.Node | None, prefix: tuple[str, ...]) -> None:
        if not isinstance(node, yaml.MappingNode):
            return
        for key, value in node.value:
            path = (*prefix, str(key.value))
            self.lines[path] = key.start_mark.line + 1
            self._index(value, path)

    def line(self, path: tuple[str, ...]) -> int:
        return self.lines.get(path, 1)

    def get(self, path: tuple[str, ...]) -> tuple[bool, Any]:
        value: Any = self.data
        for part in path:
            if not isinstance(value, dict) or part not in value:
                return False, None
            value = value[part]
        return True, value


def _from_yaml(item: SettingDef, value: Any) -> Any:
    """Check a value from the file (or `overrides`) against the field type."""
    if value is None:
        if item.optional:
            return None
        raise ValueError("null is not allowed here")
    kind = item.base_type
    if kind == "str" and isinstance(value, str):
        return value
    if kind == "int" and isinstance(value, int) and not isinstance(value, bool):
        return value
    if (
        kind == "float"
        and isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    ):
        return float(value)
    if kind == "bool" and isinstance(value, bool):
        return value
    if kind == "list[str]" and isinstance(value, list) and all(isinstance(x, str) for x in value):
        return list(value)
    if (
        kind == "dict[str, str]"
        and isinstance(value, dict)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
    ):
        return dict(value)
    if kind == "dict" and _is_object(value):
        return dict(value)
    if kind == "list[dict]" and isinstance(value, list) and all(map(_is_object, value)):
        return list(value)
    raise ValueError(f"{json.dumps(value, default=str)} is not a {kind}")


def _is_object(value: Any) -> bool:
    """A mapping that JSON keeps as it is: YAML also makes dates, and keys that are no text
    (`on` is true there)."""
    if not isinstance(value, dict):
        return False
    try:
        return bool(json.loads(json.dumps(value, allow_nan=False)) == value)
    except (TypeError, ValueError):
        return False


def _from_env(item: SettingDef, text: str) -> Any:
    """Convert text from the environment to the field type."""
    if text == "" and item.optional:
        return None
    kind = item.base_type
    if kind == "str":
        return text
    if kind == "int":
        if re.fullmatch(r"\s*[+-]?\d+\s*", text):
            return int(text)
        raise ValueError(f"{text!r} is not an int")
    if kind == "float":
        try:
            number = float(text)
        except ValueError:
            number = math.nan
        if math.isfinite(number):
            return number
        raise ValueError(f"{text!r} is not a float")
    if kind == "bool":
        if text.strip().lower() in _TRUE:
            return True
        if text.strip().lower() in _FALSE:
            return False
        raise ValueError(f"{text!r} is not a bool (true, false, 1, 0, yes, no)")
    if kind == "list[str]":
        if text.strip().startswith("["):
            return _from_yaml(item, _json(text, "a JSON array of strings"))
        return [part.strip() for part in text.split(",")] if text.strip() else []
    if kind == "dict[str, str]":
        return _from_yaml(item, _json(text, "a JSON object of strings"))
    if kind == "dict":
        return _from_yaml(item, _json(text, "a JSON object"))
    if kind == "list[dict]":
        return _from_yaml(item, _json(text, "a JSON array of objects"))
    raise ValueError(f"unknown type {item.type}")


def _json(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{text!r} is not {what}") from error


def _put(values: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    for part in path[:-1]:
        values = values.setdefault(part, {})
    values[path[-1]] = value


def _overrides_for(address: str, overrides: Mapping[str, Any] | None) -> dict[str, Any]:
    """The overrides of this address as a nested mapping, like the YAML file's data."""
    nested: dict[str, Any] = {}
    for key, value in (overrides or {}).items():
        if key.startswith(address + "."):
            _put(nested, tuple(key[len(address) + 1 :].split(".")), value)
    return nested


def resolve(
    defs: tuple[SettingDef, ...],
    address: str,
    config_dir: str | Path,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
    *,
    toml: str = "skein.toml",
    base: Base | None = None,
) -> Resolved:
    """Resolve the settings `defs` of `address` (for example `drivers.model`).

    `overrides` (the `settings=` of `run_flow`) act as the YAML layer and beat the file.
    `base` is a lower layer, such as the binding this one extends: it counts when
    neither the file nor the environment has a value. `toml` is the location given to
    problems found in the environment.
    """
    file = _File(settings_file(address, config_dir))
    problems: list[Problem] = [file.problem] if file.problem else []
    given = _overrides_for(address, overrides)
    values: dict[str, Any] = {}
    secret_env: dict[str, str] = {}
    unset_env: dict[str, str] = {}
    optional_env: dict[str, tuple[str, ...]] = {}
    sources: dict[str, SettingSource] = {}
    secrets: list[Problem] = []
    where = str(file.path)

    def at(path: tuple[str, ...]) -> Location:
        return Location(where, file.line(path))

    problems.extend(_unknown(defs, file, given, address, at))
    for path, item in leaves(defs):
        dotted = ".".join(path)
        full = f"{address}.{dotted}"
        variable = env_name(full)
        in_override, override = _get(given, path)
        in_file, value = (True, override) if in_override else file.get(path)
        if in_file:
            if item.secret:
                problems.append(
                    Problem(
                        "C004",
                        f"{full} is a secret and cannot be written in {file.path.name}",
                        at(path),
                        f"Remove it from the file and set {variable} in the environment.",
                    )
                )
                sources[dotted] = "missing"
                continue
            try:
                _put(values, path, _from_yaml(item, value))
                sources[dotted] = "file"
            except ValueError as error:
                problems.append(
                    Problem(
                        "C005",
                        f"{full}: {error}",
                        at(path),
                        f"Write a {item.type} for {dotted} in {file.path.name}.",
                    )
                )
                sources[dotted] = "missing"
            continue
        text = environ.get(variable)
        if text is not None and not (item.secret and text == ""):
            if item.secret:
                secret_env[dotted] = variable
                sources[dotted] = "env"
                continue
            try:
                _put(values, path, _from_env(item, text))
                sources[dotted] = "env"
            except ValueError as error:
                problems.append(
                    Problem(
                        "C005",
                        f"{full}: {error} (from {variable})",
                        Location(toml, 1),
                        f"Set {variable} to a {item.type}, or write {dotted} in {where}.",
                    )
                )
                sources[dotted] = "missing"
            continue
        if base is not None and base.resolved.sources.get(dotted) in ("file", "env"):
            sources[dotted] = f"from {base.name}"
            if item.secret:
                secret_env[dotted] = base.resolved.secret_env[dotted]
            else:
                _put(values, path, _get(base.resolved.values, path)[1])
            continue
        if not item.required:
            _put(values, path, item.default)
            sources[dotted] = "default"
            if item.secret:
                inherited = base.resolved.optional_env.get(dotted, ()) if base is not None else ()
                optional_env[dotted] = (variable, *inherited)
            continue
        sources[dotted] = "missing"
        supply = (
            f"Set {variable} in the environment."
            if item.secret
            else f"Write {dotted} in {where}, or set {variable} in the environment."
        )
        if base is not None and base.address:
            supply += f" Or give it to {base.name}: {env_name(f'{base.address}.{dotted}')}."
        problem = Problem("C003", f"{full} is required and has no value", Location(toml, 1), supply)
        problems.append(problem)
        if item.secret:
            secrets.append(problem)
            unset_env[dotted] = variable
    return Resolved(
        values,
        secret_env,
        sources,
        tuple(problems),
        tuple(secrets),
        unset_env=unset_env,
        optional_env=optional_env,
    )


def from_toml(
    defs: tuple[SettingDef, ...],
    data: Mapping[str, Any],
    address: str,
    toml: str,
    table: str | None = None,
) -> Base:
    """The layer of a table in `skein.toml`, checked against the schema. `table`: its name, when
    that is not the address."""
    here = Location(toml, 1)
    values: dict[str, Any] = {}
    sources: dict[str, SettingSource] = {}
    problems: list[Problem] = []
    known = leaves(defs)
    for path, item in known:
        dotted = ".".join(path)
        there, value = _get(dict(data), path)
        if not there:
            continue
        if item.secret:
            text = f"{address}.{dotted} is a secret and cannot be written in skein.toml"
            hint = f"Remove it and set {env_name(f'{address}.{dotted}')} in the environment."
            problems.append(Problem("C004", text, here, hint))
            continue
        try:
            _put(values, path, _from_yaml(item, value))
            sources[dotted] = "file"
        except ValueError as error:
            text = f"{address}.{dotted}: {error} (from [{table or address}] in skein.toml)"
            problems.append(Problem("C005", text, here, f"Write a {item.type} for {dotted}."))
    for name in _names(data, defs):
        text = f"{address}.{name} is not a setting of this {address}"
        hint = "Remove the key or correct its name; `skein config` lists the settings."
        problems.append(Problem("C006", text, here, hint))
    return Base("skein.toml", Resolved(values, {}, sources, tuple(problems)))


def _names(data: Mapping[str, Any], defs: tuple[SettingDef, ...], prefix: str = "") -> list[str]:
    """The keys the schema does not know."""
    known = {item.name: item for item in defs}
    found = []
    for name, value in data.items():
        item = known.get(name)
        if item is None:
            found.append(prefix + name)
        elif item.type == GROUP and isinstance(value, Mapping):
            found += _names(value, item.children, f"{prefix}{name}.")
    return found


def _get(data: dict[str, Any], path: tuple[str, ...]) -> tuple[bool, Any]:
    value: Any = data
    for part in path:
        if not isinstance(value, dict) or part not in value:
            return False, None
        value = value[part]
    return True, value


def _unknown(
    defs: tuple[SettingDef, ...],
    file: _File,
    given: dict[str, Any],
    address: str,
    at: Any,
) -> list[Problem]:
    """C006 for keys the schema does not know; C005 for a group that is not a mapping."""
    found: list[Problem] = []

    def walk(data: Any, schema: tuple[SettingDef, ...], prefix: tuple[str, ...]) -> None:
        if not isinstance(data, dict):
            return
        known = {item.name: item for item in schema}
        for key, value in data.items():
            path = (*prefix, str(key))
            item = known.get(str(key))
            if item is None:
                found.append(
                    Problem(
                        "C006",
                        f"{address}.{'.'.join(path)} is not a setting of this {address}",
                        at(path),
                        "Remove the key or correct its name; `skein config` lists the settings.",
                    )
                )
            elif item.type == GROUP:
                if not isinstance(value, dict):
                    found.append(
                        Problem(
                            "C005",
                            f"{address}.{'.'.join(path)}: a group needs a mapping",
                            at(path),
                            f"Write {'.'.join(path)} as a mapping of its settings.",
                        )
                    )
                else:
                    walk(value, item.children, path)

    walk(file.data, defs, ())
    walk(given, defs, ())
    return found
