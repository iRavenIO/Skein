"""Trigger writers: what starts a flow (docs/18 · Trigger packages). Nothing listens inside Skein: a
writer turns the `START` lines of a project into the configuration of a platform. A package
registers one in the entry point group `skein.triggers`; the entry point's name is its name."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

GROUP = "skein.triggers"
# The start steps of the core, in `skein.builtin.start`.
EVERY_ID = "skein.builtin.start:Every"
EVERY_DAY_ID = "skein.builtin.start:EveryDay"


@dataclass(frozen=True)
class StartLine:
    """The `START` line of one flow."""

    flow: str  # its path from the project root, with `/`
    step: str  # the name of the step
    # What is known without a run: the values in the line and those of `[config]`. A duration is
    # its seconds. A parameter that only a run knows, and a secret, is left out.
    params: dict[str, Any] = field(default_factory=dict)
    step_id: str = ""  # `module:Name`, when the name alone does not say whose step it is
    # The names of the variables that can hold a secret of the flow, sorted; never a value. A run
    # may do without one of them, such as an optional setting, and an empty one counts as not set.
    secrets: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProjectInfo:
    name: str  # `[project] name`
    root: Path
    timezone: str = "UTC"  # `[skein] timezone`, that of `START every day at …`


@runtime_checkable
class Trigger(Protocol):
    name: str

    def accepts(self, start: StartLine) -> bool:
        """Whether this platform can start the flow as the line says."""
        ...

    def write(self, starts: Sequence[StartLine], project: ProjectInfo) -> dict[str, str]:
        """The files for the lines it accepted: path from the project root -> content. The writer
        touches no file, and the same lines always give the same files."""
        ...

    def listen(self, starts: Sequence[StartLine], on_event: Callable[[dict], None]) -> None:  # type: ignore[type-arg]
        """For a later version. Nothing calls it; raise `NotImplementedError`."""
        ...


def load_triggers() -> tuple[dict[str, Trigger], dict[str, str]]:
    """The installed writers by name, and for those that cannot be used the reason."""
    writers: dict[str, Trigger] = {}
    refused: dict[str, str] = {}
    for entry in entry_points(group=GROUP):
        package = getattr(getattr(entry, "dist", None), "name", None) or "a package"
        if entry.name in writers or entry.name in refused:
            writers.pop(entry.name, None)
            refused[entry.name] = "two or more packages register it"
            continue
        try:
            loaded = entry.load()
            writer = loaded() if isinstance(loaded, type) else loaded
        except Exception as error:
            refused[entry.name] = f"{package}: {type(error).__name__}: {error}"
            continue
        if isinstance(writer, Trigger):
            writers[entry.name] = writer
        else:
            refused[entry.name] = f"{package}: it has no name, accepts, write and listen"
    return dict(sorted(writers.items())), refused


def cron_of(start: StartLine) -> str | None:
    """A schedule of the core as the five fields of cron. None for another line, and for an
    interval that cron cannot say: it must divide an hour or a day, or be a week."""
    if start.step_id == EVERY_DAY_ID and "time" in start.params:
        hour, _, minute = str(start.params["time"]).partition(":")
        return f"{int(minute)} {int(hour)} * * *"
    if start.step_id != EVERY_ID or "interval" not in start.params:
        return None
    minutes, rest = divmod(float(start.params["interval"]), 60)
    if rest or minutes < 1:
        return None
    count = int(minutes)
    if count == 1:
        return "* * * * *"
    if count < 60:
        return f"*/{count} * * * *" if 60 % count == 0 else None
    hours, rest = divmod(count, 60)
    if rest:
        return None
    if hours == 1:
        return "0 * * * *"
    if hours < 24:
        return f"0 */{hours} * * *" if 24 % hours == 0 else None
    return {24: "0 0 * * *", 168: "0 0 * * 0"}.get(hours)
