"""Step base classes, keyword decorators, Retry and File."""

from __future__ import annotations

import inspect
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Any, ClassVar

from skein.language.keywords import parse_duration
from skein.model.definitions import ParamDef, RetryPolicy, StepDef
from skein.sdk import rules as rules_module


@dataclass(frozen=True, init=False)
class File:
    path: Path

    def __init__(self, path: str | Path) -> None:
        object.__setattr__(self, "path", Path(path))

    @property
    def name(self) -> str:
        return self.path.name

    def read_text(self) -> str:
        return self.path.read_text()

    def read_bytes(self) -> bytes:
        return self.path.read_bytes()


def _seconds(value: str | timedelta, field: str) -> float:
    try:
        duration = parse_duration(value) if isinstance(value, str) else value
    except OverflowError as error:
        raise ValueError(f"{field} is too large") from error
    if not isinstance(duration, timedelta) or duration.total_seconds() <= 0:
        raise ValueError(f"{field} must be a positive duration")
    return duration.total_seconds()


@dataclass(frozen=True)
class Retry:
    attempts: int
    delay: str | timedelta
    backoff: float = 2.0
    max_delay: str | timedelta = "60s"
    retry_on: tuple[str, ...] = ("error", "timeout", "crashed")
    unsafe_ok: bool = False

    def __post_init__(self) -> None:
        if (
            isinstance(self.attempts, bool)
            or not isinstance(self.attempts, int)
            or self.attempts < 1
        ):
            raise ValueError("retry attempts must be a positive integer")
        if not math.isfinite(self.backoff) or self.backoff < 1:
            raise ValueError("retry backoff must be finite and at least 1")
        _seconds(self.delay, "retry delay")
        _seconds(self.max_delay, "retry max_delay")
        if any(reason not in {"failed", "error", "timeout", "crashed"} for reason in self.retry_on):
            raise ValueError("retry_on must contain failed, error, timeout or crashed")

    def to_policy(self) -> RetryPolicy:
        return RetryPolicy(
            self.attempts,
            _seconds(self.delay, "retry delay"),
            self.backoff,
            _seconds(self.max_delay, "retry max_delay"),
            tuple(self.retry_on),
            self.unsafe_ok,
        )


def _snake(name: str) -> str:
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()


class Step:
    pattern: ClassVar[str] = ""
    description: ClassVar[str] = ""
    params: ClassVar[dict[str, str]] = {}
    examples: ClassVar[list[str]] = []
    name: ClassVar[str] = ""
    drivers: ClassVar[dict[str, list[str]]] = {}
    env: ClassVar[list[str]] = []
    outputs: ClassVar[dict[str, object]] = {}
    rules: ClassVar[dict[str, str]] = {}
    cache: ClassVar[bool] = False
    dry_outputs: ClassVar[dict[str, Any] | None] = None
    codes: ClassVar[dict[int, str]] = {}
    retry: ClassVar[Retry | None] = None
    timeout: ClassVar[str | timedelta] = "60s"
    needs: ClassVar[list[str]] = []
    default_needs: ClassVar[bool] = True
    keyword: ClassVar[str] = ""
    kind_name: ClassVar[str] = ""
    allowed_methods: ClassVar[frozenset[str]] = frozenset()
    required_method: ClassVar[str] = ""
    fn: ClassVar[Callable[..., Any]]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "name" not in cls.__dict__:
            cls.name = _snake(cls.__name__)
        if "description" not in cls.__dict__ and cls.__doc__:
            cls.description = inspect.cleandoc(cls.__doc__).splitlines()[0]
        methods = {"run", "begin", "check", "on_failure", "cleanup"}
        forbidden = methods.intersection(cls.__dict__) - cls.allowed_methods
        if forbidden:
            raise TypeError(
                f"{cls.__name__} does not allow methods: {', '.join(sorted(forbidden))}"
            )
        if "__init__" in cls.__dict__:
            raise TypeError(
                "steps must not define an initializer; use parameters and the driver store"
            )
        if cls.pattern:
            if not cls.required_method or not callable(getattr(cls, cls.required_method, None)):
                raise TypeError(
                    f"{cls.__name__} must define {cls.required_method or 'a main method'}"
                )
            cls._parameters()
            cls._rules()

    @classmethod
    def _rules(cls) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
        """The parameter rules, the output rules and the type name of every output. A rule
        string that does not parse is a `TypeError` naming the step, the field and the rule."""
        from skein.sdk.patterns import compile_pattern, output_type_name

        known = {p.name for p in compile_pattern(cls.pattern).params} | {"text", "table"}
        known |= set(cls._parameters()[1])
        parameter_rules: dict[str, str] = {}
        for name, text in cls.rules.items():
            if name not in known:
                raise TypeError(f"{cls.__name__}: rules for unknown parameter {name!r}")
            try:
                rules_module.parse(text)
            except ValueError as error:
                raise TypeError(f"{cls.__name__}: rules[{name!r}]: {error}") from None
            parameter_rules[name] = text
        output_rules: dict[str, str] = {}
        types: dict[str, str] = {}
        for name, value in cls.outputs.items():
            if isinstance(value, str) and rules_module.is_rule_text(value):
                try:
                    types[name] = rules_module.type_name(rules_module.parse(value))
                except ValueError as error:
                    raise TypeError(f"{cls.__name__}: outputs[{name!r}]: {error}") from None
                output_rules[name] = value
            else:
                types[name] = output_type_name(value)
        return parameter_rules, output_rules, types

    @classmethod
    def _parameters(cls) -> tuple[tuple[ParamDef, ...], tuple[str, ...]]:
        # Import here because pattern conversion uses the File class above.
        from skein.sdk.patterns import compile_pattern

        definitions = compile_pattern(cls.pattern).params
        names = {param.name for param in definitions}
        method = inspect.unwrap(getattr(cls, cls.required_method))
        parameters = list(inspect.signature(method).parameters.values())
        if parameters and parameters[0].name == "self":
            parameters.pop(0)
        if not parameters or parameters.pop(0).name != "ctx":
            raise TypeError(f"{cls.required_method} must take ctx as its first argument")
        extra = []
        found = set()
        for parameter in parameters:
            if parameter.kind not in (parameter.POSITIONAL_OR_KEYWORD, parameter.KEYWORD_ONLY):
                raise TypeError("step parameters must accept keyword arguments")
            found.add(parameter.name)
            if parameter.name in names or parameter.name in ("text", "table"):
                continue
            if cls.keyword == "Watch" and parameter.name == "event":
                continue
            if cls.keyword != "Start" or parameter.default is parameter.empty:
                raise TypeError(f"parameter {parameter.name} is not in the pattern")
            extra.append(parameter.name)
        if missing := names - found:
            raise TypeError(
                f"pattern parameters missing from {cls.required_method}: "
                + ", ".join(sorted(missing))
            )
        return tuple(
            ParamDef(p.name, p.type, cls.params.get(p.name, "")) for p in definitions
        ), tuple(extra)

    @classmethod
    def to_def(cls) -> StepDef:
        if not cls.pattern or not cls.keyword:
            raise TypeError("a step must have a pattern and keyword")
        parameter_rules, output_rules, types = cls._rules()
        params, extra = cls._parameters()
        if unknown := cls.params.keys() - {p.name for p in params}:
            raise TypeError(f"descriptions for unknown parameters: {', '.join(sorted(unknown))}")
        if any(
            isinstance(code, bool) or not isinstance(code, int) or not 2 <= code <= 99
            for code in cls.codes
        ):
            raise ValueError("declared codes must be integers from 2 to 99")
        if len(set(cls.codes.values())) != len(cls.codes):
            raise ValueError("code names must be unique")
        return StepDef(
            id=f"{cls.__module__}:{cls.__qualname__}",
            keyword=cls.keyword,
            kind=cls.kind_name,
            pattern=cls.pattern,
            description=cls.description,
            name=cls.name,
            params=params,
            extra_params=extra,
            examples=tuple(cls.examples),
            drivers={name: tuple(caps) for name, caps in cls.drivers.items()},
            env=tuple(cls.env),
            outputs=types,
            rules=parameter_rules,
            output_rules=output_rules,
            cache=bool(cls.cache),
            dry_outputs=dict(cls.dry_outputs) if cls.dry_outputs is not None else None,
            codes=dict(cls.codes),
            retry=cls.retry.to_policy() if cls.retry else None,
            timeout_s=_seconds(cls.timeout, "timeout"),
            needs=tuple(cls.needs),
            default_needs=cls.default_needs,
            methods=frozenset(m for m in cls.allowed_methods if callable(getattr(cls, m, None))),
            poll_s=_seconds(cls.poll, "poll") if issubclass(cls, Wait) else None,
            check_timeout_s=_seconds(cls.check_timeout, "check_timeout")
            if issubclass(cls, Wait)
            else None,
            events=tuple(cls.events) if issubclass(cls, Watch) else (),
            blocking=cls.blocking if issubclass(cls, Watch) else False,
            only=tuple(cls.only) if issubclass(cls, Watch) else (),
            source_file=inspect.getsourcefile(cls) or "",
            table=cls._takes("table"),
        )

    @classmethod
    def _takes(cls, name: str) -> bool:
        """Whether the main method has a parameter of this name."""
        method = inspect.unwrap(getattr(cls, cls.required_method))
        return name in inspect.signature(method).parameters


class Start(Step):
    keyword = "Start"
    kind_name = "start"
    allowed_methods = frozenset({"run"})
    required_method = "run"


class Then(Step):
    keyword = "Then"
    kind_name = "task"
    allowed_methods = frozenset({"run", "on_failure", "cleanup"})
    required_method = "run"
    timeout = "5min"


class Given(Then):
    """A task step that reads best after GIVEN; it matches GIVEN, WHEN and THEN lines."""

    keyword = "Given"


class When(Then):
    """A task step that reads best after WHEN; it matches GIVEN, WHEN and THEN lines."""

    keyword = "When"


class Wait(Step):
    keyword = "Wait"
    kind_name = "wait"
    allowed_methods = frozenset({"begin", "check", "on_failure", "cleanup"})
    required_method = "check"
    timeout = "1h"
    poll: ClassVar[str | timedelta] = "30s"
    check_timeout: ClassVar[str | timedelta] = "60s"


class Watch(Step):
    keyword = "Watch"
    kind_name = "watch"
    allowed_methods = frozenset({"run"})
    required_method = "run"
    events: ClassVar[list[str]] = []
    blocking: ClassVar[bool] = False
    only: ClassVar[list[str]] = ["Then", "Wait"]  # step keywords; a task keyword means all three


def _decorate(
    base: type[Step], pattern: str, fields: dict[str, Any]
) -> Callable[[Callable[..., Any]], type[Step]]:
    valid = set(Step.__annotations__) | set(base.__annotations__)
    valid -= {"keyword", "kind_name", "allowed_methods", "required_method", "fn", "pattern"}
    if unknown := fields.keys() - valid:
        raise TypeError(f"unknown step fields: {', '.join(sorted(unknown))}")

    def decorate(fn: Callable[..., Any]) -> type[Step]:
        @wraps(fn)
        def main(self: Step, *args: Any, **kwargs: Any) -> Any:
            return fn(*args, **kwargs)

        attrs = {
            "__module__": fn.__module__,
            "__qualname__": fn.__qualname__,
            "__doc__": fn.__doc__,
            "pattern": pattern,
            "fn": staticmethod(fn),
            base.required_method: main,
            **fields,
        }
        return type(fn.__name__, (base,), attrs)

    return decorate


def start(pattern: str, **fields: Any) -> Callable[[Callable[..., Any]], type[Step]]:
    return _decorate(Start, pattern, fields)


def given(pattern: str, **fields: Any) -> Callable[[Callable[..., Any]], type[Step]]:
    return _decorate(Given, pattern, fields)


def when(pattern: str, **fields: Any) -> Callable[[Callable[..., Any]], type[Step]]:
    return _decorate(When, pattern, fields)


def then(pattern: str, **fields: Any) -> Callable[[Callable[..., Any]], type[Step]]:
    return _decorate(Then, pattern, fields)


def wait(pattern: str, **fields: Any) -> Callable[[Callable[..., Any]], type[Step]]:
    return _decorate(Wait, pattern, fields)


def watch(pattern: str, **fields: Any) -> Callable[[Callable[..., Any]], type[Step]]:
    return _decorate(Watch, pattern, fields)
