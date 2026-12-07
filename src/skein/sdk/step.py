"""Step base classes, keyword decorators, Retry and File."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, init=False)
class File:
    path: Path

    def __init__(self, path: str | Path) -> None:
        object.__setattr__(self, "path", Path(path))

    @property
    def name(self) -> str:
        return self.path.name

    def read_text(self) -> str:
        return self.path.read_text()

    def read_bytes(self) -> bytes:
        return self.path.read_bytes()
