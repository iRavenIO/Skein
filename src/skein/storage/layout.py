"""Paths inside a run's folder."""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from secrets import token_hex

from skein.storage.store import DirectoryStore, open_store


def _name(name: str) -> str:
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError("a layout name must be one path component")
    return name


@dataclass(frozen=True)
class RunLayout:
    run_id: str
    store: DirectoryStore | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        _name(self.run_id)
        if self.store is None:
            object.__setattr__(self, "store", open_store("file://.runs", self.run_id))

    @property
    def run_json(self) -> str:
        return "run.json"

    @property
    def plan_json(self) -> str:
        return "plan.json"

    @property
    def journal(self) -> str:
        return "journal.jsonl"

    @property
    def core_log(self) -> str:
        return "skein.log"

    @property
    def lock(self) -> str:
        return "lock"

    def context_snapshot(self, frame: str) -> str:
        if any(part in (".", "..") for part in frame.split("/")):
            raise ValueError("invalid frame id")
        return f"context/{_name(frame.replace('/', '.'))}.json"

    def step_dir(self, execution: int, ref: str) -> str:
        if execution < 1:
            raise ValueError("execution numbers start at 1")
        return f"steps/{execution:04d}-{_name(ref)}"

    def attempt_dir(self, execution: int, ref: str, attempt: int) -> str:
        if attempt < 1:
            raise ValueError("attempt numbers start at 1")
        return f"{self.step_dir(execution, ref)}/attempt-{attempt}"

    def hook_dir(self, execution: int, ref: str, phase: str) -> str:
        if phase not in ("on_failure", "cleanup"):
            raise ValueError("hook phase must be on_failure or cleanup")
        return f"{self.step_dir(execution, ref)}/{phase}"

    def files_dir(self, execution: int, ref: str) -> str:
        return f"{self.step_dir(execution, ref)}/files"

    def driver_state(self, name: str) -> str:
        return f"driver-state/{_name(name)}"

    def job_json(self, directory: str) -> str:
        return str(PurePosixPath(directory) / "job.json")

    def result_json(self, directory: str) -> str:
        return str(PurePosixPath(directory) / "result.json")

    def step_log(self, directory: str) -> str:
        return str(PurePosixPath(directory) / "step.log")


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + token_hex(2)
