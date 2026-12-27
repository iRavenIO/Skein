"""Stop the processes of one test project, as a machine that stops would."""

import os
import signal
import subprocess
import time
from contextlib import suppress
from pathlib import Path

QUIET_S = 0.2  # as long as no process may be seen; one that starts a program shows none


def pids_of(root: Path) -> list[int]:
    """The processes that name the folder of the project in their command."""
    table = subprocess.run(
        ["ps", "-ww", "-e", "-o", "pid=,command="], capture_output=True, text=True, check=True
    ).stdout
    rows = [row.strip().partition(" ") for row in table.splitlines()]
    return [int(pid) for pid, _, command in rows if f"{root}/" in command and pid != own()]


def own() -> str:
    return str(os.getpid())


def stop_all(root: Path) -> None:
    """Kill every process of the project, and return when none is left. A worker that the engine
    was starting when it died still has the command of the engine for a moment, and becomes a
    worker after that; it is found because the command of the engine names the folder too."""
    deadline = time.monotonic() + 30
    quiet_since = None
    while quiet_since is None or time.monotonic() - quiet_since < QUIET_S:
        assert time.monotonic() < deadline, f"processes of {root} do not end"
        found = pids_of(root)
        for pid in found:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        if found:
            quiet_since = None
        elif quiet_since is None:
            quiet_since = time.monotonic()
        time.sleep(0.02)
