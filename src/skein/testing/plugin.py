"""The pytest plugin."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest


def pytest_configure(config: pytest.Config) -> None:
    """The mark `own_executor`, and the switches of `skein.testing.switches`, which are not loaded
    when none is set."""
    config.addinivalue_line(
        "markers",
        "own_executor: the test needs its own executor; SKEIN_TEST_EXECUTOR leaves it as it is",
    )
    if not any(name.startswith("SKEIN_TEST_") for name in os.environ):
        return
    from skein.testing.switches import install

    patch = pytest.MonkeyPatch()
    install(patch)
    config.add_cleanup(patch.undo)


@pytest.hookimpl(tryfirst=True)  # before the fixtures: they may run a flow
def pytest_runtest_setup(item: pytest.Item) -> None:
    if "SKEIN_TEST_EXECUTOR" in os.environ:
        from skein.testing.switches import KEEP

        KEEP.clear()
        if item.get_closest_marker("own_executor") is not None:
            KEEP.set()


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
