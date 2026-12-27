"""The text of one flow that is given and not read from its file: what an editor holds before it
is saved (docs/11)."""

from __future__ import annotations

import os
from contextlib import suppress
from pathlib import Path

from skein.model.feature import FEATURE_SUFFIX
from skein.model.origin import inside


def flow_path(root: str | Path, flow: str | Path) -> Path:
    """The path of a flow whose text is given. The file need not exist. Raises `ValueError`
    when it cannot be a flow of the project."""
    path = Path(os.path.abspath(Path(root) / flow))
    if path.suffix != FEATURE_SUFFIX:
        raise ValueError(f"{flow}: Skein flow files end in {FEATURE_SUFFIX}")
    if path.is_dir():
        raise ValueError(f"{flow} is a folder, not a flow")
    if inside(path, Path(root).absolute()) is None:
        raise ValueError(f"{flow} is not in the project {root}")
    return path


def same_file(one: Path, other: Path) -> bool:
    with suppress(OSError):
        if one.samefile(other):
            return True
    return one.resolve() == other.resolve()
