"""The pytest plugin."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def skein_project(tmp_path: Path) -> Callable[[str | Path], Path]:
    """Copy a project folder into a temporary folder and return the copy's path."""

    def copy(source: str | Path) -> Path:
        target = tmp_path / "skein_project" / Path(source).resolve().name
        shutil.copytree(
            source, target, ignore=shutil.ignore_patterns(".runs", "__pycache__", ".git")
        )
        return target

    return copy
