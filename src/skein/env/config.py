"""Load skein.toml."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from skein.model.definitions import RetryPolicy
from skein.model.feature import Location
from skein.model.plan import Problem


@dataclass(frozen=True)
class DriverBinding:
    use: str
    env_map: dict[str, str] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)
    contract: str | None = None


@dataclass(frozen=True)
class ExecutorInstance:
    name: str
    type: str
    offers: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    tag_settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    store: str = "direct"
    project: str = "mounted"


@dataclass(frozen=True)
class StepOverride:
    needs: tuple[str, ...] | None = None
    default_needs: bool | None = None
    timeout: float | None = None
    retry: RetryPolicy | None = None


@dataclass(frozen=True)
class ProjectConfig:
    features: str = "features/"
    config_dir: str = "config/"
    log_level: str = "info"
    wait: str = "block"
    step_sources: tuple[str, ...] = ()
    drivers: dict[str, DriverBinding] = field(default_factory=dict)
    default_needs: tuple[str, ...] = ()
    executor_order: tuple[str, ...] = ("local",)
    executors: dict[str, ExecutorInstance] = field(
        default_factory=lambda: {"local": ExecutorInstance("local", "local")}
    )
    store_url: str = "file://.runs"
    step_overrides: dict[str, StepOverride] = field(default_factory=dict)
    inputs_env: dict[str, str] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    env_defaults: dict[str, str] = field(default_factory=dict)
    max_output_bytes: int = 1048576
    cache: bool = True  # the result cache of steps that ask for it (docs/20)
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
        text = path.read_text()
        data = tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as error:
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


class _Loader:
    def __init__(self, path: Path, text: str) -> None:
        self.path, self.text = path, text
        self.problems: list[Problem] = []

    def problem(self, key: str, message: str) -> None:
        line = next(
            (
                i
                for i, text in enumerate(self.text.splitlines(), 1)
                if text.strip().startswith((f"[{key}", f"{key.rsplit('.', 1)[-1]} ="))
            ),
            1,
        )
        self.problems.append(
            Problem(
                "C002",
                f"{key}: {message}",
                Location(str(self.path), line),
                "Correct this setting in skein.toml.",
            )
        )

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

    def load(self, data: dict[str, Any], root: Path) -> ProjectConfig:
        known = {
            "skein",
            "use",
            "drivers",
            "needs",
            "executors",
            "store",
            "steps",
            "inputs",
            "config",
            "env",
        }
        for unknown in data.keys() - known:
            self.problem(unknown, "unknown top-level table")
        tables = {name: self.table(data.get(name, {}), name) for name in known}
        skein = tables["skein"]
        allowed = {"features", "config", "log_level", "wait", "max_output_bytes", "cache"}
        for unknown in skein.keys() - allowed:
            self.problem(f"skein.{unknown}", "unknown setting")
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
        cache = skein.get("cache", True)
        if not isinstance(cache, bool):
            self.problem("skein.cache", "must be true or false")
            cache = True
        drivers = {}
        for name, value in tables["drivers"].items():
            binding = self.table(value, f"drivers.{name}")
            use = self.string(binding.get("use", ""), f"drivers.{name}.use")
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
            )
        executors = {}
        entries = tables["executors"] or {"local": {"type": "local"}}
        for name, value in entries.items():
            if name == "order":
                continue
            instance = self.table(value, f"executors.{name}")
            access = self.string(instance.get("store", "direct"), f"executors.{name}.store")
            project = self.string(instance.get("project", "mounted"), f"executors.{name}.project")
            if access != "direct":
                self.problem(
                    f"executors.{name}.store",
                    "V1 supports direct only; sync arrives with remote backends in phases 3–5",
                )
            if project != "mounted":
                self.problem(
                    f"executors.{name}.project",
                    "V1 supports mounted only; image and snapshot arrive in phases 3–5",
                )
            executors[name] = ExecutorInstance(
                name,
                self.string(instance.get("type", name), f"executors.{name}.type"),
                self.strings(instance.get("offers", []), f"executors.{name}.offers"),
                self.table(instance.get("options", {}), f"executors.{name}.options"),
                {
                    tag: self.table(settings, f"executors.{name}.tags.{tag}")
                    for tag, settings in self.table(
                        instance.get("tags", {}), f"executors.{name}.tags"
                    ).items()
                },
                access,
                project,
            )
        order = self.strings(entries.get("order", list(executors)), "executors.order")
        if (
            not order
            or len(set(order)) != len(order)
            or any(name not in executors for name in order)
        ):
            self.problem("executors.order", "must list distinct configured executor names")
        store_url = self.string(tables["store"].get("url", "file://.runs"), "store.url")
        if not store_url.startswith("file://") or not store_url[7:]:
            self.problem(
                "store.url", "V1 supports file:// stores only; remote stores arrive in phases 3–5"
            )
        overrides = {name: self.override(name, value) for name, value in tables["steps"].items()}
        default_sources = ["steps/"] if (root / "steps").is_dir() else []
        return ProjectConfig(
            features=self.string(skein.get("features", "features/"), "skein.features"),
            config_dir=self.string(skein.get("config", "config/"), "skein.config"),
            log_level=log_level,
            wait=wait,
            step_sources=self.strings(tables["use"].get("steps", default_sources), "use.steps"),
            drivers=drivers,
            default_needs=self.strings(tables["needs"].get("default", []), "needs.default"),
            executor_order=order,
            executors=executors,
            store_url=store_url,
            step_overrides=overrides,
            inputs_env=self.mapping(tables["inputs"].get("env", {}), "inputs.env"),
            config=self.expand(tables["config"]),
            env_defaults=self.mapping(tables["env"], "env"),
            max_output_bytes=max_bytes,
            cache=cache,
            problems=tuple(self.problems),
        )

    def override(self, name: str, value: Any) -> StepOverride:
        key = f"steps.{name}"
        table = self.table(value, key)
        needs = self.strings(table["needs"], key + ".needs") if "needs" in table else None
        default = table.get("default_needs")
        if default is not None and not isinstance(default, bool):
            self.problem(key + ".default_needs", "must be a boolean")
            default = None
        timeout = self.duration(table["timeout"], key + ".timeout") if "timeout" in table else None
        policy = None
        if "retry" in table:
            retry = self.table(table["retry"], key + ".retry")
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
