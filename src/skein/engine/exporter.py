"""The process that sends the spans of a run to a tracer (docs/17 · Tracing). The engine starts it
and goes on; what it needs, secrets too, goes to it through a pipe, and the end of the pipe tells
it that the engine has ended, also when that was killed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from skein.storage.store import DirectoryStore

END_WAIT_S = 10.0  # the longest that the engine waits for the last spans
REPORT = "tracing.json"  # in the run folder: what was sent, and the last fault


class Exporter:
    def __init__(self, store: DirectoryStore, use: str) -> None:
        self.store, self.use = store, use
        self.process: subprocess.Popen[bytes] | None = None
        self.fault = ""  # why it did not start

    def start(
        self, given: Mapping[str, Any], environ: Mapping[str, str], folder: str | Path
    ) -> None:
        """Start the process in `folder`. A run never fails for it."""
        paths = [environ.get("PYTHONPATH", ""), str(Path(__file__).resolve().parents[2])]
        env = {**environ, "PYTHONPATH": os.pathsep.join(path for path in paths if path)}
        run = self.store.root.name
        command = [sys.executable, "-m", "skein.tracing", "--store", self.store.url, "--run", run]
        try:
            self.process = subprocess.Popen(
                command,
                cwd=folder,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,  # Ctrl-C is for the engine
            )
            assert self.process.stdin is not None
            self.process.stdin.write((json.dumps(given) + "\n").encode())
            self.process.stdin.flush()
        except (OSError, ValueError) as error:
            self.fault = f"it did not start: {error}"

    def finish(self) -> str:
        """Wait for the last spans, at most `END_WAIT_S`; what went wrong, or nothing."""
        process = self.process
        if process is None:
            return self._warning(self.fault)
        if process.stdin is not None:
            with suppress(OSError):
                process.stdin.close()
        try:
            status = process.wait(END_WAIT_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            return self._warning(f"it was still sending after {END_WAIT_S:g} s and was stopped")
        report = self._report()
        lost = report.get("lost", 0)
        faults = [self._fault_of(report, status, "the others" if lost else "all spans")]
        if lost:
            spans = "1 span was" if lost == 1 else f"{lost} spans were"
            faults.insert(0, f"{spans} lost: {report.get('lost_reason')}")
        return self._warning("; ".join(fault for fault in faults if fault))

    def _fault_of(self, report: Mapping[str, Any], status: int, rest: str) -> str:
        """Why spans are missing that the tracer did not give up itself, or came late."""
        failed, unsent = report.get("failed", 0), report.get("unsent", 0)
        if unsent:
            return f"{unsent} spans were not sent: {report.get('error')}"
        if status != 0:
            return str(report.get("error") or f"it ended with status {status}")
        if failed:
            times = "once" if failed == 1 else f"{failed} times"
            return f"it failed {times} and then sent {rest}: {report['error']}"
        return ""

    def _warning(self, fault: str) -> str:
        return f"the tracer {self.use}: {fault}" if fault else ""

    def _report(self) -> dict[str, Any]:
        try:
            found = json.loads(self.store.read_bytes(REPORT))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}
