"""The engine as a job: what it masks (docs/10 · Secrets)."""

import json
import traceback
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.api import engine_worker
from skein.model.stores import StoreError
from skein.storage.mirror import SETTINGS_VARIABLE, StoreSettings
from skein.testing.stores import MemoryRoot
from skein.worker import __main__ as worker

DRIVER = '''from skein import Driver, capability


class Files(Driver):
    """Objects."""

    env = ["BOX_KEY:secret", "BOX_REGION"]

    @capability(read_only=True)
    def read(self, path: str) -> str:
        """Read."""
'''


@pytest.mark.parametrize("variable", ["BOX_KEY", "OTHER_KEY"])
def test_an_error_of_the_store_has_no_secret_variable_of_its_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    moved = "" if variable == "BOX_KEY" else 'env = { BOX_KEY = "OTHER_KEY" }\n'
    (project / "kept.py").write_text(DRIVER)
    (project / "skein.toml").write_text(
        '[store]\nurl = "box://bucket"\n[drivers.box]\nuse = "kept:Files"\n' + moved
    )
    monkeypatch.setenv(variable, "made-up-value-77")
    monkeypatch.setenv("BOX_REGION", "made-up-region")
    opened = SimpleNamespace(
        scheme="box", open=lambda url, settings: MemoryRoot(f"memory://{tmp_path.name}")
    )
    entry = SimpleNamespace(name="box", dist=SimpleNamespace(name="package"), load=lambda: opened)
    monkeypatch.setattr("skein.sdk.stores.entry_points", lambda group: [entry])

    def fails(sk: Skein, run_id: str, command: Mapping[str, Any]) -> None:
        raise sk.store_error(StoreError("got made-up-value-77 in made-up-region"))

    monkeypatch.setattr(engine_worker, "_run", fails)
    command: dict[str, Any] = {"action": "run", "on": "far", "drivers": {}, "wait": None}
    command |= {"project": "shop", "flow": None, "globs": {}}
    job: Any = SimpleNamespace(
        run_id="abc123",
        params={"command": command},
        options={"store": {"url": "box://bucket"}, "project": {}},
    )
    # What the submitting side gives to the engine.
    environ = Skein(project).open_run("abc123").worker_settings().env()  # type: ignore[attr-defined]
    assert variable in json.loads(environ[SETTINGS_VARIABLE])["held"]
    environ[variable] = "made-up-value-77"
    result = engine_worker.work(job, project, tmp_path / "work", tmp_path / "logs", environ)
    assert "got *** in made-up-region" in str(result.message)
    assert "made-up-value-77" not in str(result.message)


def _refusing(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A store that cannot be opened and says the secrets, and the variables of a worker."""

    def open_(url: str, settings: Mapping[str, Any]) -> None:
        raise RuntimeError(f"refused {settings['key']} and made-up-value-77")

    opened = SimpleNamespace(scheme="box", open=open_)
    entry = SimpleNamespace(name="box", dist=SimpleNamespace(name="package"), load=lambda: opened)
    monkeypatch.setattr("skein.sdk.stores.entry_points", lambda group: [entry])
    given = StoreSettings({}, {"key": "BOX_SETTING"}, ("BOX_KEY",))
    return {**given.env(), "BOX_SETTING": "made-up-setting-12", "BOX_KEY": "made-up-value-77"}


def test_an_engine_that_cannot_open_the_store_says_no_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    environ = _refusing(monkeypatch)
    job: Any = SimpleNamespace(
        run_id="abc123",
        params={"command": {"on": "far"}},
        options={"store": {"url": "box://bucket"}, "project": {}},
    )
    with pytest.raises(StoreError, match=r"refused \*\*\* and \*\*\*") as raised:
        engine_worker.work(job, tmp_path, tmp_path / "work", tmp_path / "logs", environ)
    assert "made-up" not in "".join(traceback.format_exception(raised.value))


def test_a_worker_that_cannot_open_the_store_says_no_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in _refusing(monkeypatch).items():
        monkeypatch.setenv(name, value)
    args = ["--project", str(tmp_path), "--store", "box://bucket", "--access", "sync"]
    assert worker.main([*args, "--job", "abc123/steps/0001-x/attempt-1"]) == 2
    said = "".join(capsys.readouterr())
    assert "refused *** and ***" in said and "made-up" not in said
