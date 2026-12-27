"""Shared fixtures. In-process runs use a fake clock for retry delays."""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from skein.look.command import started
from skein.sdk import loading

REPOSITORY = Path(__file__).resolve().parent.parent

# Skein shows less in a CI and folds its lines there. A test sees what a person sees, wherever it
# runs; a test about a CI sets these names itself.
for name in ("CI", "GITHUB_ACTIONS", "GITLAB_CI"):
    os.environ.pop(name, None)


@pytest.fixture(scope="session", autouse=True)
def temporary_folders(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Run folders that `run_flow` keeps go under pytest's own temp folder, which
    pytest prunes, instead of piling up in the system temp folder."""
    previous = tempfile.tempdir
    tempfile.tempdir = str(tmp_path_factory.mktemp("tmp"))
    yield
    tempfile.tempdir = previous


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The delays the engine asked to sleep, recorded instead of slept."""
    delays: list[float] = []
    monkeypatch.setattr(
        "skein.engine.runtime.EngineRuntime.sleep", lambda self, seconds: delays.append(seconds)
    )
    return delays


@pytest.fixture(autouse=True)
def not_under_uv_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests run under `uv run`; the commands that they read are those of a person who did
    not, so no command to copy begins with it."""
    monkeypatch.delenv("UV_RUN_RECURSION_DEPTH", raising=False)


@pytest.fixture(autouse=True)
def nothing_left_of_the_test_before() -> Iterator[None]:
    """A process of Skein runs one command; the tests run hundreds. The `--root` of one is not
    said in the next. A flow that a test runs without a folder makes this repository a project,
    and the next project with a folder `tests` would then unload the tests themselves."""
    started()
    yield
    loading._PROJECT_ROOTS.discard(REPOSITORY)
