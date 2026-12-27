"""`Command`: what a package registers in the entry point group `skein.commands` to add a
command to `skein` (docs/21 · Command packages)."""

from __future__ import annotations

import argparse
from typing import Protocol, runtime_checkable

GROUP = "skein.commands"


@runtime_checkable
class Command(Protocol):
    """A command of `skein`. The entry point's name is the command's name. `run` gets no
    `Skein` object: a command may run outside a project and builds one when it needs it.
    Its return value is the exit status (docs/11 · Exit statuses)."""

    help: str  # one line, shown by skein --help

    def arguments(self, parser: argparse.ArgumentParser) -> None: ...

    def run(self, args: argparse.Namespace) -> int: ...
