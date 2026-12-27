"""Where a project was when a run started. A run can go on in a copy of the project elsewhere: the
names that the plan has from the first place are used there too."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Origin:
    project: str  # its folder, without links
    flow: str | None = None  # the flow file, relative to the project; None when it is outside
    # What each path or pattern of a `files` parameter stood for.
    globs: dict[str, list[str]] = field(default_factory=dict)

    @staticmethod
    def of(data: Mapping[str, Any]) -> Origin | None:
        """That of a `run.json`; None for a run that an older core began in a folder store."""
        found = data.get("origin")
        if not isinstance(found, dict):
            return None
        return Origin(found["project"], found.get("flow"), found.get("globs", {}))

    def to_json(self) -> dict[str, Any]:
        return {"project": self.project, "flow": self.flow, "globs": self.globs}


def inside(path: Path, root: Path) -> str | None:
    """The path relative to the project, or None when it is outside."""
    for file, folder in ((path, root), (path.resolve(), root.resolve())):
        if file.is_relative_to(folder):
            return file.relative_to(folder).as_posix()
    return None
