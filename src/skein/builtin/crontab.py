"""The trigger writer `crontab` (docs/06 · Schedules): one line for each flow with a schedule. It
makes a text; installing it is for the person who runs the machine."""

from __future__ import annotations

import shlex
from collections.abc import Callable, Sequence

from skein.sdk.triggers import ProjectInfo, StartLine, cron_of

PATH = "deploy/skein.crontab"
HEAD = """\
# The schedules of the flows of this project. Do not edit: write the START lines of the flows.
# Times are in the time zone below. A cron that does not know CRON_TZ uses that of the machine.
"""


class Crontab:
    name = "crontab"

    def accepts(self, start: StartLine) -> bool:
        return cron_of(start) is not None and _one_line(start.flow)

    def write(self, starts: Sequence[StartLine], project: ProjectInfo) -> dict[str, str]:
        if not starts:
            return {}
        if not _one_line(str(project.root)):
            raise ValueError("a crontab cannot name a folder with a line break in its path")
        lines = [
            f"{cron_of(start)} {_command(start.flow, project)}\n"
            for start in sorted(starts, key=lambda start: start.flow)
        ]
        return {PATH: "".join([HEAD, f"CRON_TZ={project.timezone}\n", *lines])}

    def listen(self, starts: Sequence[StartLine], on_event: Callable[[dict], None]) -> None:  # type: ignore[type-arg]
        raise NotImplementedError("cron does not listen")


def _command(flow: str, project: ProjectInfo) -> str:
    text = f"cd {shlex.quote(str(project.root))} && skein run {shlex.quote(flow)}"
    return text.replace("%", "\\%")  # cron ends the command at a bare one


def _one_line(text: str) -> bool:
    return "\n" not in text and "\r" not in text
