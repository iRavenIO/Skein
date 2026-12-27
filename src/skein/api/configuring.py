"""What `skein config` shows: every setting, its value and where it came from."""

from __future__ import annotations

from collections.abc import Mapping

from skein.api.placing import instance_secrets
from skein.api.project import Project
from skein.api.results import ConfigEntry, ConfigReport, _config_entries
from skein.env.services import ServiceTable
from skein.env.settings import PROJECT
from skein.env.tracing import MAX_CAPTURE_BYTES, TracingTable
from skein.model.plan import Problem
from skein.registry.services import address_of, resolve_service
from skein.registry.settings import (
    resolve_binding,
    resolve_log_service,
    resolve_tracing_service,
)
from skein.sdk.settings import settings_defs
from skein.services.log import ADDRESS as LOG_ADDRESS
from skein.services.log import LogSettings
from skein.services.tracing import ADDRESS as TRACING_ADDRESS


class Configuring(Project):
    """The settings of a project, for people."""

    def config_report(self, address: str | None = None) -> ConfigReport:
        """Every setting of a binding (`model` or `drivers.model`), of a service
        (`services.<name>`), of the log service (`services.log`) or of the tracer
        (`services.tracing`), with its value and where it came from. Without an address: all.
        Raises `ValueError` for a name the project does not have."""
        environment = self.environment
        if address == PROJECT and PROJECT not in self.config.drivers:
            return self._project_report(environment)
        services = [address_of(name) for name in self.registry.services]
        core = [LOG_ADDRESS, *([TRACING_ADDRESS] if self.config.tracing.use else [])]
        known = [*self.config.drivers, *services, *core]
        wanted = known
        if address is not None:
            name, own = address.removeprefix("drivers."), (*services, *core)
            if name not in known:
                raise ValueError(
                    f"no driver binding or service named {address!r}; "
                    f"known: {', '.join(n if n in own else f'drivers.{n}' for n in known)}"
                )
            wanted = [name]
        entries: list[ConfigEntry] = []
        problems: list[Problem] = []
        for name in wanted:
            if name == LOG_ADDRESS:
                defs = settings_defs(LogSettings)
                _, found = resolve_log_service(self.registry, environment, self.settings)
                where = LOG_ADDRESS
            elif name == TRACING_ADDRESS:
                tracing = resolve_tracing_service(self.registry, environment, self.settings)
                defs, found, where = tracing.defs, tracing.resolved, TRACING_ADDRESS
                entries += _tracing_entries(self.config.tracing)
            elif name in services:
                service = self.registry.services[name.removeprefix("services.")]
                defs, where = service.settings, name
                found = resolve_service(
                    self.registry, service.table.name, environment, self.settings
                )
                entries += _service_entries(service.table)
            else:
                defs = self.registry.settings.get(name, ())
                found = resolve_binding(self.registry, name, environment, self.settings)
                where = f"drivers.{name}"
            problems += found.problems
            entries += _config_entries(where, defs, found, environment)
        if address is None and self.project_settings is not None:
            report = self._project_report(environment)
            entries, problems = [*entries, *report.entries], [*problems, *report.problems]
        if address is None:
            entries += instance_secrets(self)
        return ConfigReport(tuple(entries), tuple(problems))

    def _project_report(self, environment: Mapping[str, str]) -> ConfigReport:
        """The project's own settings; without a schema, the keys of `[config]` as they are."""
        typed = self.project_settings
        if typed is not None:
            entries = _config_entries(PROJECT, typed.defs, typed.resolved, environment)
            return ConfigReport(tuple(entries), typed.resolved.problems)
        return ConfigReport(
            tuple(
                ConfigEntry(f"{PROJECT}.{name}", type(value).__name__, value, "file", False, "")
                for name, value in self.config.config.items()
            ),
            (),
        )


def _tracing_entries(table: TracingTable) -> list[ConfigEntry]:
    """What `[tracing]` says itself, before the tracer's own settings."""
    size, usual = table.max_capture_bytes, MAX_CAPTURE_BYTES
    source = "default" if size == usual else "from skein.toml"
    doc = "The most of a request, and of an answer, that is kept."
    return [
        ConfigEntry("tracing.use", "str", table.use, "from skein.toml", False, "The tracer."),
        ConfigEntry("tracing.max_capture_bytes", "int", size, source, False, doc),
    ]


def _service_entries(table: ServiceTable) -> list[ConfigEntry]:
    """What the table says of the service itself, before the service's own settings."""
    where = address_of(table.name)
    return [
        ConfigEntry(
            f"{where}.{name}",
            kind,
            value,
            "from skein.toml" if name in table.written else "default",
            False,
            doc,
        )
        for name, kind, value, doc in (
            ("use", "str", table.use, "The class of the service."),
            ("requires", "list[str]", list(table.requires), "The tags that place its job."),
            (
                "ready_timeout",
                "float",
                table.ready_timeout_s,
                "How many seconds a line waits for it.",
            ),
        )
    ]
