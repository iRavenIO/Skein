"""Shared fixtures. In-process runs use a fake clock for retry delays."""

import pytest


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The delays the engine asked to sleep, recorded instead of slept."""
    delays: list[float] = []
    monkeypatch.setattr(
        "skein.engine.runtime.EngineRuntime.sleep", lambda self, seconds: delays.append(seconds)
    )
    return delays
