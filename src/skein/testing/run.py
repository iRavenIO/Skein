"""run_flow and plan_flow."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from skein.api import Run, Skein
from skein.model.plan import Problem
from skein.sdk.driver import Driver


def _root(feature: Path, root: str | Path | None) -> Path:
    """The given root, else the nearest folder above the flow with a skein.toml."""
    if root is not None:
        return Path(root)
    start = Path(os.path.abspath(feature)).parent if feature.is_absolute() else Path.cwd()
    return next(
        (folder for folder in (start, *start.parents) if (folder / "skein.toml").exists()),
        Path.cwd(),
    )


def run_flow(
    path: str | Path,
    inputs: Mapping[str, Any] | None = None,
    drivers: Mapping[str, Driver] | None = None,
    root: str | Path | None = None,
    dry_run: bool = False,
    settings: Mapping[str, Any] | None = None,
    sample: int | None = None,
    cache: bool = False,
) -> Run:
    """Plan and run a flow on the inline executor in a temporary runs folder."""
    feature = Path(path)
    # The folder outlives the call so a test can inspect the run. The run log goes beside
    # it, so a test never writes into the project (unless it sets services.log.dir).
    runs = tempfile.mkdtemp(prefix="skein-runs-")
    merged = {"services.log.dir": str(Path(runs) / "logs"), **(settings or {})}
    project = Skein(_root(feature, root), runs=runs, settings=merged)
    return project.run(
        feature,
        inputs,
        executor="inline",
        driver_objects=drivers,
        dry_run=dry_run,
        sample=sample,
        cache=cache,
    )


def plan_flow(
    path: str | Path,
    inputs: Mapping[str, Any] | None = None,
    root: str | Path | None = None,
) -> list[Problem]:
    """Plan a flow without running it; return the problems."""
    feature = Path(path)
    return list(Skein(_root(feature, root)).plan(feature, inputs).problems)
