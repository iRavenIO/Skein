"""The core log of a run, and what the console shows."""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import TextIO

from skein.storage.store import RunStore

Mask = Callable[[str], str]


def _same(text: str) -> str:
    return text


def append_log(store: RunStore, path: str, message: str, mask: Mask = _same) -> None:
    target = store.local_path(path)
    if target is None:
        raise OSError("V1 logs require a local run store")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as stream:
        stream.write(f"{datetime.now(UTC).isoformat()} {mask(message.rstrip())}\n")


class _CoreHandler(logging.Handler):
    def __init__(self, store: RunStore, path: str, mask: Mask) -> None:
        super().__init__()
        self.store, self.path, self.mask = store, path, mask

    def emit(self, record: logging.LogRecord) -> None:
        append_log(self.store, self.path, f"{record.levelname} {record.getMessage()}", self.mask)


def core_logger(
    store: RunStore, path: str, level: str = "info", mask: Mask = _same
) -> logging.Logger:
    """`skein.log`: a Python logger whose lines are masked and appended to the run."""
    logger = logging.Logger(f"skein.run.{path}", level=level.upper())
    logger.addHandler(_CoreHandler(store, path, mask))
    return logger


class Console:
    """Step log lines prefixed with their reference name; short engine messages."""

    def __init__(self, stream: TextIO | None = None, mask: Mask = _same) -> None:
        self.stream = stream or sys.stdout
        self.mask = mask
        isatty = getattr(self.stream, "isatty", lambda: False)
        self.color = bool(isatty()) and "NO_COLOR" not in os.environ

    def _write(self, text: str) -> None:
        self.stream.write(text + "\n")
        self.stream.flush()

    def step_lines(self, ref: str, lines: Iterable[str]) -> None:
        for line in lines:
            self._write(f"{ref} | {self.mask(line)}")

    def engine(self, message: str) -> None:
        text = self.mask(message)
        self._write(f"\033[2m{text}\033[0m" if self.color else text)

    def summary(self, lines: Iterable[str]) -> None:
        for line in lines:
            self._write(self.mask(line))


def summary_lines(
    status: str,
    exit_status: int,
    path: Iterable[str],
    executions: int,
    retries: int,
    metrics: Mapping[str, float],
    folder: str,
    warnings: Iterable[str] = (),
    skip_reason: str | None = None,
    dry_skipped: Iterable[str] | None = None,
) -> list[str]:
    totals = ", ".join(f"{name} {value:g}" for name, value in sorted(metrics.items()))
    lines = [
        f"Run {status} (exit status {exit_status})",
        *([f"  skipped: {skip_reason}"] if skip_reason is not None else []),
        f"  path: {' > '.join(path) or '-'}",
        f"  executions: {executions}, retries: {retries}",
        f"  metrics: {totals or 'none'}",
        f"  folder: {folder}",
    ]
    lines += [f"  warning: {warning}" for warning in warnings]
    if dry_skipped is not None:
        skipped = list(dry_skipped)
        lines.append(f"  dry run: {len(skipped)} line(s) not executed")
        lines += [f"    {entry}" for entry in skipped]
    return lines
