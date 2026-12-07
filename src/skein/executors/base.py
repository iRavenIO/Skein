"""Shared executor helpers."""

from collections.abc import Iterator

from skein.env.config import ExecutorInstance
from skein.model.job import RunInfo, StepJob
from skein.model.protocols import Handle
from skein.model.result import Result


class BaseExecutor:
    type_name = ""
    # Tags this type acts on. A tag it offers but does not enforce is a promise by the
    # platform owner, and skein plan says so. The V1 types enforce nothing.
    enforces: frozenset[str] = frozenset()

    def __init__(self, config: ExecutorInstance | None = None) -> None:
        self.config = config or ExecutorInstance(self.type_name, self.type_name)
        self.name = self.config.name
        self.offers = set(self.config.offers)
        self.run: RunInfo | None = None

    def prepare(self, run: RunInfo) -> None:
        self.run = run

    def submit(self, job: StepJob) -> Handle:
        raise NotImplementedError

    def wait(self, handle: Handle) -> Result:
        raise NotImplementedError

    def logs(self, handle: Handle) -> Iterator[str]:
        return iter(())

    def cancel(self, handle: Handle) -> None:
        raise NotImplementedError

    def find(self, job_id: str) -> Handle | None:
        return None
