"""What the API does with the result cache of the run store."""

from __future__ import annotations

import shutil
from pathlib import Path


def clear(runs: Path) -> Path | None:
    """Remove `<runs>/.cache/`: the results and the hashes of input files. Returns
    the folder removed, or None when there was none."""
    folder = runs / ".cache"
    if not folder.is_dir():
        return None
    shutil.rmtree(folder)
    return folder
