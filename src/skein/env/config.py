"""Load skein.toml."""

from __future__ import annotations

import os
import re
import tomllib
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from skein.env.places import DEFAULT_STORE, ExecutorInstance, read_executors, read_store
from skein.env.services import ServiceTable, read_services
from skein.env.tracing import TracingTable, read_tracing
from skein.model.definitions import RetryPolicy
from skein.model.feature import Location
from skein.model.plan import Problem

__all__ = [
    "DriverBinding",
    "ExecutorInstance",
    "ProjectConfig",
    "StepOverride",
    "config_duration",
    "cpu_count",
    "load_config",
]


def cpu_count() -> int:
    return os.cpu_count() or 1


@dataclass(frozen=True)
class DriverBinding:
    use: str
    env_map: dict[str, str] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)
    contract: str | None = None
    extends: str | None = None  # the binding whose settings are the lowest layer (docs/17)
    replaced: bool = False  # by a fake, with `--driver`: its settings are never resolved


@dataclass(frozen=True)
class StepOverride:
    needs: tuple[str, ...] | None = None
    default_needs: bool | None = None
    timeout: float | None = None
    retry: RetryPolicy | None = None


@dataclass(frozen=True)
class ProjectConfig:
    name: str = ""  # [project] name; without it, the name of the root folder
    flows: str = "flows/"
    config_dir: str = "config/"
    input_changed: str = "fail"  # or "warn": an input that changed during the run
    log_level: str = "info"
    timezone: str = "UTC"  # of `START every day at …`
    wait: str = "block"
    step_sources: tuple[str, ...] = ()
    drivers: dict[str, DriverBinding] = field(default_factory=dict)
    default_needs: tuple[str, ...] = ()
    executor_order: tuple[str, ...] = ("local",)
    executors: dict[str, ExecutorInstance] = field(
        default_factory=lambda: {"local": ExecutorInstance("local", "local")}
    )
    store_url: str = DEFAULT_STORE
    store_cache: str = ".runs"  # the local side of a store that is no folder
    store_binding: str | None = None  # the driver binding whose settings the store gets
    step_overrides: dict[str, StepOverride] = field(default_factory=dict)
    inputs_env: dict[str, str] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    env_defaults: dict[str, str] = field(default_factory=dict)
    max_output_bytes: int = 1048576
    max_parallel: int = field(default_factory=cpu_count)  # jobs at the same time, in one run
    cache: bool = True  # the result cache of steps that ask for it (docs/20)
    sources: dict[str, str] = field(default_factory=dict)  # URI scheme -> driver binding
    services: dict[str, ServiceTable] = field(default_factory=dict)  # what `SERVE` can name
    tracing: TracingTable = field(default_factory=TracingTable)
    together: tuple[tuple[str, ...], ...] = ()  # `[ci]`: lines of one flow that share a job
    problems: tuple[Problem, ...] = ()


def config_duration(value: object) -> float:
    if not isinstance(value, str):
        raise ValueError("write a duration with ms, s, min, m, h or d")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s|min|m|h|d)", value)
    if not match:
        raise ValueError("write a duration with ms, s, min, m, h or d")
    result = (
        float(match[1]) * {"ms": 0.001, "s": 1, "min": 60, "m": 60, "h": 3600, "d": 86400}[match[2]]
    )
    if not 0 < result < float("inf"):
        raise ValueError("write a finite positive duration")
    return result


def load_config(root: str | Path) -> ProjectConfig:
    path = Path(root) / "skein.toml"
    try:
        text = path.read_text(encoding="utf-8")
        data = tomllib.loads(text)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return ProjectConfig(
            problems=(
                Problem(
                    "C001",
                    f"cannot load skein.toml: {error}",
                    Location(str(path), getattr(error, "lineno", 1)),
                    "Create or correct skein.toml in the project root.",
                ),
            )
        )
    loader = _Loader(path, text)
    return loader.load(data, Path(root))


def key_line(text: str, key: str) -> int:
    """The line of a key in a TOML text: from the header of its table on, else the first that
    looks like it."""
    lines = [line.strip() for line in text.splitlines()]
    parts = key.split(".")
    for split in range(len(parts) - 1, 0, -1):
        header = f"[{'.'.join(parts[:split])}]"
        found = next((i for i, text in enumerate(lines) if text.startswith(header)), None)
        if found is None:
            continue
        for i in range(found + 1, len(lines)):
            if lines[i].startswith("["):
                break
            if re.match(rf"{re.escape(parts[split])}\s*[=.]", lines[i]):
                return i + 1
        break
    starts = (f"[{key}", f"{parts[-1]} =")
    return next((i for i, text in enumerate(lines, 1) if text.startswith(starts)), 1)


class _Loader:
    def __init__(self, path: Path, text: str) -> None:
        self.path, self.text = path, text
        self.problems: list[Problem] = []

    def problem(self, key: str, message: str, hint: str = "") -> None:
        self.problems.append(
            Problem(
                "C002",
                f"{key}: {message}",
                Location(str(self.path), self.line(key)),
                hint or "Correct this setting in skein.toml.",
            )
        )

    def line(self, key: str) -> int:
        return key_line(self.text, key)

    def known(self, table: dict[str, Any], key: str, names: str, hint: str = "") -> None:
        """A problem for each key that no code reads."""
        for unknown in table.keys() - set(names.split()):
            self.problem(f"{key}.{unknown}", "unknown setting", hint)

    def table(self, value: Any, key: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            self.problem(key, "must be a table")
            return {}
        return value

    def string(self, value: Any, key: str, default: str = "") -> str:
        if not isinstance(value, str):
            self.problem(key, "must be a string")
            return default
        return value

    def strings(self, value: Any, key: str) -> tuple[str, ...]:
        if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
            self.problem(key, "must be an array of strings")
            return ()
        return tuple(value)

    def mapping(self, value: Any, key: str) -> dict[str, str]:
        return {k: self.string(v, f"{key}.{k}") for k, v in self.table(value, key).items()}

    def duration(self, value: Any, key: str) -> float | None:
        try:
            return config_duration(value)
        except ValueError as error:
            self.problem(key, str(error))
            return None

    def timezone(self, value: Any) -> str:
        name = self.string(value, "skein.timezone")
        with suppress(OSError, ValueError, KeyError):
            if name == "UTC" or ZoneInfo(name):
                return name
        self.problem("skein.timezone", 'must be a time zone such as "Europe/Berlin"')
        return "UTC"

    def load(self, data: dict[str, Any], root: Path) -> ProjectConfig:
        known = {
            "skein",
            "project",
            "use",
            "drivers",
            "needs",
            "executors",
            "store",
            "steps",
            "inputs",
            "config",
            "env",
            "sources",
            "services",
            "tracing",
            "ci",
        }
        for unknown in data.keys() - known:
            self.problem(unknown, "unknown top-level table")
        tables = {name: self.table(data.get(name, {}), name) for name in known}
        skein = tables["skein"]
        allowed = {
            "flows",
            "config",
            "log_level",
            "wait",
            "max_output_bytes",
            "max_parallel",
            "cache",
            "input_changed",
            "timezone",
        }
        for unknown in skein.keys() - allowed:
            self.problem(
                f"skein.{unknown}",
                "is skein.flows now; `skein migrate flow` changes a project"
                if unknown == "features"
                else "unknown setting",
            )
        self.known(tables["project"], "project", "name")
        self.known(tables["ci"], "ci", "together")
        self.known(tables["use"], "use", "steps")
        self.known(tables["needs"], "needs", "default")
        self.known(tables["inputs"], "inputs", "env")
        config_dir = self.string(skein.get("config", "config/"), "skein.config")
        project_name = self.string(
            tables["project"].get("name", root.resolve().name), "project.name"
        )
        if not project_name.strip():
            self.problem("project.name", "must not be empty")
        wait = self.string(skein.get("wait", "block"), "skein.wait")
        if wait not in ("block", "exit"):
            self.problem("skein.wait", "must be block or exit")
        log_level = self.string(skein.get("log_level", "info"), "skein.log_level")
        if log_level not in ("debug", "info", "warning", "error", "critical"):
            self.problem("skein.log_level", "unknown log level")
        max_bytes = skein.get("max_output_bytes", 1048576)
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
            self.problem("skein.max_output_bytes", "must be a positive integer")
            max_bytes = 1048576
        parallel = skein.get("max_parallel", cpu_count())
        if isinstance(parallel, bool) or not isinstance(parallel, int) or parallel < 1:
            self.problem("skein.max_parallel", "must be a whole number of 1 or more")
            parallel = 1
        cache = skein.get("cache", True)
        if not isinstance(cache, bool):
            self.problem("skein.cache", "must be true or false")
            cache = True
        input_changed = skein.get("input_changed", "fail")
        if input_changed not in ("fail", "warn"):
            self.problem("skein.input_changed", 'must be "fail" or "warn"')
            input_changed = "fail"
        drivers = {}
        written = {n: self.table(v, f"drivers.{n}") for n, v in tables["drivers"].items()}
        for name, own in written.items():
            self.known(
                own,
                f"drivers.{name}",
                "use contract env options extends",
                f"Put a setting of the driver in {config_dir.rstrip('/')}/drivers/{name}.yaml.",
            )
            binding, extends = self.extended(name, own, written)
            use = self.string(binding.get("use", ""), f"drivers.{name}.use")
            if not use and "extends" in own:
                continue  # reported: what it extends cannot be used
            if not use:
                self.problem(f"drivers.{name}.use", "must name a driver implementation or fake")
            contract = binding.get("contract")
            if contract is not None:
                contract = self.string(contract, f"drivers.{name}.contract")
            if use.startswith("fake:") and not contract:
                self.problem(f"drivers.{name}.contract", "a fake needs its contract class")
            drivers[name] = DriverBinding(
                use,
                self.mapping(binding.get("env", {}), f"drivers.{name}.env"),
                self.table(binding.get("options", {}), f"drivers.{name}.options"),
                contract,
                extends,
            )
        store = read_store(self, tables["store"])
        entries = tables["executors"] or {"local": {"type": "local"}}
        executors = read_executors(self, entries, store.url)
        order = self.strings(entries.get("order", list(executors)), "executors.order")
        if (
            not order
            or len(set(order)) != len(order)
            or any(name not in executors for name in order)
        ):
            self.problem("executors.order", "must list distinct configured executor names")
        overrides = {name: self.override(name, value) for name, value in tables["steps"].items()}
        default_sources = ["steps/"] if (root / "steps").is_dir() else []
        return ProjectConfig(
            name=project_name,
            flows=self.string(skein.get("flows", "flows/"), "skein.flows"),
            config_dir=config_dir,
            log_level=log_level,
            timezone=self.timezone(skein.get("timezone", "UTC")),
            wait=wait,
            step_sources=self.strings(tables["use"].get("steps", default_sources), "use.steps"),
            drivers=drivers,
            default_needs=self.strings(tables["needs"].get("default", []), "needs.default"),
            executor_order=order,
            executors=executors,
            store_url=store.url,
            store_cache=store.cache,
            store_binding=store.binding,
            step_overrides=overrides,
            inputs_env=self.mapping(tables["inputs"].get("env", {}), "inputs.env"),
            config=self.expand(tables["config"]),
            env_defaults=self.mapping(tables["env"], "env"),
            max_output_bytes=max_bytes,
            max_parallel=parallel,
            cache=cache,
            input_changed=input_changed,
            sources=self.sources(tables["sources"]),
            services=read_services(self, tables["services"], written),
            tracing=read_tracing(self, tables["tracing"]),
            together=self.together(tables["ci"].get("together", [])),
            problems=tuple(self.problems),
        )

    def together(self, value: Any) -> tuple[tuple[str, ...], ...]:
        if not isinstance(value, list):
            self.problem("ci.together", "must be an array of arrays of line keys")
            return ()
        return tuple(self.strings(group, "ci.together") for group in value)

    def extended(
        self, name: str, own: dict[str, Any], written: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, Any], str | None]:
        """A binding with the keys it takes from the one it extends, and that one's name."""
        key = f"drivers.{name}.extends"
        if "extends" not in own:
            return own, None
        base = self.string(own["extends"], key)
        if base not in written:
            self.problem(key, f"unknown driver binding {base!r}")
        elif "extends" in written[base]:
            further = written[base]["extends"]
            self.problem(key, f"{base!r} itself extends {further!r}; only one level is allowed")
        elif own.get("use", written[base].get("use")) != written[base].get("use"):
            theirs = written[base].get("use")
            self.problem(key, f"use is {own['use']!r}, but that of {base!r} is {theirs!r}")
        else:
            return {**written[base], **own}, base
        return own, None

    def sources(self, data: dict[str, Any]) -> dict[str, str]:
        """`[sources.<scheme>] binding = "<driver binding>"`."""
        found = {}
        for scheme, value in data.items():
            table = self.table(value, f"sources.{scheme}")
            self.known(table, f"sources.{scheme}", "binding")
            if "binding" in table:
                found[scheme.lower()] = self.string(table["binding"], f"sources.{scheme}.binding")
        return found

    def override(self, name: str, value: Any) -> StepOverride:
        key = f"steps.{name}"
        table = self.table(value, key)
        self.known(table, key, "needs default_needs timeout retry")
        needs = self.strings(table["needs"], key + ".needs") if "needs" in table else None
        default = table.get("default_needs")
        if default is not None and not isinstance(default, bool):
            self.problem(key + ".default_needs", "must be a boolean")
            default = None
        timeout = self.duration(table["timeout"], key + ".timeout") if "timeout" in table else None
        policy = None
        if "retry" in table:
            retry = self.table(table["retry"], key + ".retry")
            self.known(retry, key + ".retry", "attempts delay backoff max_delay retry_on unsafe_ok")
            delay = self.duration(retry.get("delay", "2s"), key + ".retry.delay")
            max_delay = self.duration(retry.get("max_delay", "60s"), key + ".retry.max_delay")
            attempts, backoff = retry.get("attempts", 3), retry.get("backoff", 2.0)
            reasons = self.strings(
                retry.get("retry_on", ["error", "timeout", "crashed"]), key + ".retry.retry_on"
            )
            unsafe_ok = retry.get("unsafe_ok", False)
            if not isinstance(unsafe_ok, bool):
                self.problem(key + ".retry.unsafe_ok", "must be a boolean")
                unsafe_ok = False
            if any(reason not in {"failed", "error", "timeout", "crashed"} for reason in reasons):
                self.problem(
                    key + ".retry.retry_on", "must contain failure reasons, not outcome codes"
                )
            if (
                isinstance(attempts, bool)
                or not isinstance(attempts, int)
                or attempts < 1
                or isinstance(backoff, bool)
                or not isinstance(backoff, (int, float))
                or not 1 <= backoff < float("inf")
            ):
                self.problem(
                    key + ".retry", "attempts must be positive and backoff finite and at least 1"
                )
            elif delay is not None and max_delay is not None:
                policy = RetryPolicy(
                    attempts,
                    delay,
                    backoff,
                    max_delay,
                    reasons,
                    unsafe_ok,
                )
        return StepOverride(needs, default, timeout, policy)

    def expand(self, table: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in table.items():
            current = result
            parts = key.split(".")
            for part in parts[:-1]:
                nested = current.setdefault(part, {})
                if not isinstance(nested, dict):
                    self.problem("config." + key, "conflicts with another config key")
                    break
                current = nested
            else:
                value = self.expand(value) if isinstance(value, dict) else value
                if parts[-1] in current:
                    self.problem("config." + key, "conflicts with another config key")
                else:
                    current[parts[-1]] = value
        return result
