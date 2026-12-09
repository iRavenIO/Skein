"""LogSettings: the settings of the log service, resolved at `services.log` (docs/17)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from skein.env.settings import Resolved, resolve, settings_file
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.sdk.loading import load_symbol
from skein.sdk.settings import Settings, build_settings, setting, settings_defs
from skein.storage.runlog import LEVELS, JsonlSink

ADDRESS = "services.log"


class LogSettings(Settings):
    dir: str = setting("logs", doc="Where run logs go, relative to the project root.")
    level: str = setting("info", doc="The lowest level written: debug, info, warning or error.")
    fields: dict[str, str] = setting({}, doc="Static fields added to every record's fields.")
    sink: str = setting("jsonl", doc='"jsonl", or "module:Class" implementing LogSink.')


def sink_class(spec: str, root: Path) -> type:
    """The class named by `sink`. Raises `ValueError` saying what is wrong with it."""
    if spec == "jsonl":
        return JsonlSink
    if ":" not in spec:
        raise ValueError(f'sink {spec!r} is not "jsonl" or "module:Class"')
    try:
        found = load_symbol(spec, root)
    except Exception as error:
        raise ValueError(f"sink {spec!r} cannot be loaded: {error}") from error
    if not isinstance(found, type):
        raise ValueError(f"sink {spec!r} is not a class")
    for method in ("write", "close"):
        if not callable(getattr(found, method, None)):
            raise ValueError(f"sink {spec!r} does not satisfy LogSink: it has no {method}()")
    return found


def resolve_log(
    root: Path,
    config_dir: Path,
    environ: Mapping[str, str],
    overrides: Mapping[str, Any] | None = None,
) -> tuple[LogSettings, Resolved]:
    """The log service's settings, with the problems found (`C003` to `C007`)."""
    resolved = resolve(
        settings_defs(LogSettings),
        ADDRESS,
        config_dir,
        environ,
        overrides,
        toml=str(root / "skein.toml"),
    )
    problems = list(resolved.problems)
    settings = build_settings(LogSettings, resolved.values)
    assert isinstance(settings, LogSettings)
    where = Location(str(settings_file(ADDRESS, config_dir)), 1)
    if settings.level not in LEVELS:
        problems.append(
            Problem(
                "C005",
                f"{ADDRESS}.level: {settings.level!r} is not a level",
                where,
                f"Use one of {', '.join(LEVELS)}.",
            )
        )
    try:
        sink_class(settings.sink, root)
    except ValueError as error:
        problems.append(
            Problem(
                "C005",
                f"{ADDRESS}.sink: {error}",
                where,
                'Write "jsonl", or "module:Class" for a class with write(record) and close().',
            )
        )
    return settings, Resolved(
        resolved.values, resolved.secret_env, resolved.sources, tuple(problems)
    )
