"""Shared fixtures. In-process runs use a fake clock for retry delays."""

import tempfile
from collections.abc import Iterator

import pytest


@pytest.fixture(scope="session", autouse=True)
def temporary_folders(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Run folders that `run_feature` keeps go under pytest's own temp folder, which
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
