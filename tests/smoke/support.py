"""Shared setup for smoke tests: a copy of the processes project."""

import shutil
from pathlib import Path

PROCESSES = Path(__file__).parent / "projects/processes"


def copy_processes(tmp_path: Path) -> Path:
    root = tmp_path / "processes"
    shutil.copytree(PROCESSES, root, ignore=shutil.ignore_patterns("__pycache__", ".runs"))
    return root
