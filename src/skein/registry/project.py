"""The typed settings of a project: `config/schema.py` gives `[config]` a schema (docs/17 ·
Project settings)."""

from __future__ import annotations

import importlib.util
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import ModuleType
from typing import Any

from skein.env.settings import PROJECT, Resolved, env_name, from_toml, resolve
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.settings import SettingDef
from skein.sdk.compiling import SourceLoader
from skein.sdk.loading import project_path
from skein.sdk.settings import NoValue, Settings, build_settings, settings_defs
from skein.sdk.values import SECRET_KEY

FILE = "schema.py"
CLASS = "Project"
TOML = "skein.toml"


@dataclass(frozen=True)
class ProjectSettings:
    """The schema, what each setting resolved to, and the values lines read as
    `{config.…}`: a secret is `{"$secret": <variable>}` there, never its value."""

    defs: tuple[SettingDef, ...]
    resolved: Resolved
    values: dict[str, Any]

    @property
    def problems(self) -> list[Problem]:
        """What is wrong for every run; a secret without a value matters only to the lines
        that read it."""
        missing = self.resolved.missing_secrets
        return [problem for problem in self.resolved.problems if problem not in missing]


def has_schema(root: Path, config_dir: str) -> bool:
    return (root / config_dir / FILE).is_file()


def project_settings(
    root: Path,
    config_dir: str,
    toml: Mapping[str, Any],
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> ProjectSettings:
    """The settings of a project that has a `schema.py`."""
    folder = root / config_dir
    file = folder / FILE
    try:
        with project_path(root):
            cls = _load(file)
        defs = settings_defs(cls)
    except Exception as error:
        problem = Problem(
            "C007",
            f"{file} cannot be used: {type(error).__name__}: {error}",
            Location(str(file), getattr(error, "lineno", None) or 1),
            f"Write one class {CLASS}(Settings) in it.",
        )
        return ProjectSettings((), Resolved(problems=(problem,)), dict(toml))
    where = str(root / TOML)
    written = from_toml(defs, toml, PROJECT, where)
    found = resolve(defs, PROJECT, folder, environ, overrides, toml=where, base=written)
    wrong = {name for name, source in found.sources.items() if source == "missing"}
    problems = [*written.resolved.problems, *found.problems]
    unset = {_missing(problem, defs)[0] for problem in found.missing_secrets}
    if not wrong - unset:
        problems += _checked(cls, found, environ, folder, unset)
    values = _merge(found.values, {k: {SECRET_KEY: v} for k, v in found.secret_env.items()})
    # A wrong setting is reported once, here; the lines that read it are not wrong too.
    values = _merge(values, dict.fromkeys(wrong))
    for problem in found.missing_secrets:  # a line that reads it is planned, but cannot run
        name, variable = _missing(problem, defs)
        values = _merge(values, {name: {SECRET_KEY: variable}})
    return ProjectSettings(defs, replace(found, problems=tuple(problems)), values)


def _missing(problem: Problem, defs: tuple[SettingDef, ...]) -> tuple[str, str]:
    address = problem.message.split(" ", 1)[0]
    return address.removeprefix(f"{PROJECT}."), env_name(address)


def schema_module(file: Path) -> ModuleType:
    name = "_skein_project_schema"
    spec = importlib.util.spec_from_file_location(name, file, loader=SourceLoader(name, str(file)))
    if spec is None or spec.loader is None:
        raise ImportError("cannot create a module specification")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load(file: Path) -> type[Settings]:
    cls = getattr(schema_module(file), CLASS, None)
    if not isinstance(cls, type) or not issubclass(cls, Settings):
        raise TypeError(f"it has no class {CLASS}(Settings)")
    return cls


def _checked(
    cls: type[Settings],
    found: Resolved,
    environ: Mapping[str, str],
    folder: Path,
    unset: set[str],
) -> list[Problem]:
    """What the class's own `__post_init__` refuses. It runs until it reads one of the
    secrets in `unset`, which have no value."""
    secrets = {path: environ[variable] for path, variable in found.secret_env.items()}
    try:
        build_settings(cls, found.values, secrets, without=unset)
    except NoValue:
        return []
    except (ValueError, TypeError) as error:
        text = str(error)
        for value in secrets.values():
            text = text.replace(value, "***") if value else text
        names = [name for name in found.sources if name in text]
        origin = f" (from {_origin(found.sources[names[0]], names[0])})" if names else ""
        return [
            Problem(
                "C005",
                f"{PROJECT}: {text}{origin}",
                Location(str(folder / "project.yaml"), 1),
                f"Correct the value; {folder / FILE} has the check.",
            )
        ]
    return []


def _origin(source: str, name: str) -> str:
    known = {"file": "project.yaml", "env": env_name(f"{PROJECT}.{name}")}
    return known.get(source, source.removeprefix("from "))


def _merge(values: Mapping[str, Any], more: Mapping[str, Any]) -> dict[str, Any]:
    """The nested values with those of dotted names added."""
    result = {k: dict(v) if isinstance(v, Mapping) else v for k, v in values.items()}
    for dotted, value in more.items():
        *groups, last = dotted.split(".")
        node = result
        for part in groups:
            node = node.setdefault(part, {})
        node[last] = value
    return result
