"""StepDef, DriverDef and CapabilityDef."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ParamDef:
    name: str
    type: str = "str"  # str | int | float | duration | list | file | files | json | any
    description: str = ""


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int
    delay_s: float
    backoff: float = 2.0
    max_delay_s: float = 60.0
    retry_on: tuple[str, ...] = ("error", "timeout", "crashed")
    unsafe_ok: bool = False


@dataclass(frozen=True)
class CapabilityDef:
    name: str
    read_only: bool = False
    idempotent: bool = False
    params: tuple[str, ...] = ()
    returns: str | None = None  # "module:Name" when the return type is a dataclass
    answer_schema: str | None = None  # the parameter that holds a JSON schema for the answer

    @property
    def safe(self) -> bool:
        return self.read_only or self.idempotent


@dataclass(frozen=True)
class DriverDef:
    name: str  # "module:Class" of the contract
    env: tuple[str, ...] = ()
    capabilities: tuple[CapabilityDef, ...] = ()
    # What `skein uses` reads (docs/08 · What a project uses). The parameters of capabilities
    # that name a host, and `config.<field>` for a setting that does; None: it does not say.
    hosts: tuple[str, ...] | None = field(default=None, metadata={"omit_default": True})
    # The parameters whose values a reader of the project wants by name, such as an action.
    values: tuple[str, ...] = field(default=(), metadata={"omit_default": True})

    def capability(self, name: str) -> CapabilityDef | None:
        return next((c for c in self.capabilities if c.name == name), None)


@dataclass(frozen=True)
class StepDef:
    id: str  # "module:Name"
    keyword: str
    kind: str
    pattern: str
    description: str = ""
    name: str = ""
    params: tuple[ParamDef, ...] = ()
    extra_params: tuple[str, ...] = ()  # main-method parameters not in the pattern
    examples: tuple[str, ...] = ()
    drivers: dict[str, tuple[str, ...]] = field(default_factory=dict)
    env: tuple[str, ...] = ()
    outputs: dict[str, str] = field(default_factory=dict)  # name -> type name
    dry_outputs: dict[str, Any] | None = None
    codes: dict[int, str] = field(default_factory=dict)
    retry: RetryPolicy | None = None  # None: the default for safe or not safe steps
    timeout_s: float | None = None
    needs: tuple[str, ...] = ()
    methods: frozenset[str] = frozenset()
    poll_s: float | None = None
    check_timeout_s: float | None = None
    events: tuple[str, ...] = ()
    blocking: bool = False
    only: tuple[str, ...] = ()
    source_file: str = ""
    default_needs: bool = True
    table: bool = False  # the main method takes a data table (docs/20 · Data tables)
    rules: dict[str, str] = field(default_factory=dict)  # parameter -> rule string
    output_rules: dict[str, str] = field(default_factory=dict)  # output -> rule string
    cache: bool = False  # the result of a safe line is reused (docs/20 · The result cache)
    # Name -> JSON schema the step sends to `structured` of a driver, checked before a run.
    schemas: dict[str, Any] = field(default_factory=dict, metadata={"omit_default": True})
    # Names of `drivers` that a project need not bind.
    optional_drivers: tuple[str, ...] = field(default=(), metadata={"omit_default": True})
    # `[writer] writes and [judge] checks`: how a WITH line with several bindings reads.
    using: str = field(default="", metadata={"omit_default": True})
    # The natural key of what the step does, `{to} {subject}`: the value of a bare ONCE.
    once: str = field(default="", metadata={"omit_default": True})
    details: str = ""  # the docstring after the description; for `skein describe`
