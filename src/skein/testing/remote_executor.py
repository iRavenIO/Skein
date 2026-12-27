"""`RemoteTestExecutor`: an executor whose workers share nothing with the engine but the run store,
on one machine (docs/16 · What is built)."""

from __future__ import annotations

import os
from pathlib import Path

from skein.env.config import ExecutorInstance
from skein.executors.local import LocalExecutor

TYPE = "remote-test"
# What an image would have: programs, and a place for temporary files.
IMAGE_VARIABLES = ("PATH", "TMPDIR", "SYSTEMROOT")


class RemoteTestExecutor(LocalExecutor):
    """Each job is a process that starts outside the project, gets only the variables that its
    job declares, and reaches the run through the store. It offers the tags of its instance and
    enforces none."""

    type_name = TYPE
    engine_environment = False

    def __init__(self, config: ExecutorInstance | None = None) -> None:
        super().__init__(config or ExecutorInstance(TYPE, TYPE, store="sync", project="snapshot"))

    @property
    def access(self) -> str:
        return "sync"

    @property
    def project(self) -> str:
        return "image" if self.config.project == "image" else "snapshot"

    def work_folder(self) -> str:
        return os.path.abspath(os.sep)  # as in a container without a WORKDIR

    def base_env(self) -> dict[str, str]:
        env = {name: os.environ[name] for name in IMAGE_VARIABLES if name in os.environ}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])  # skein itself
        return env
