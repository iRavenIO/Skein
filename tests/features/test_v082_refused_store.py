"""A command says why the run store refused the run (R15)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from skein.cli import main
from skein.testing.stores import MemoryRoot, MemoryStore

URL = "memory://refused"
STEPS = '''from skein import Result, then


@then("work")
def work(ctx):
    """Work."""
    return Result(0)
'''
SAID = "cannot take the lock of the run in the store: memory://refused refused"


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryRoot:
    for name, text in {
        "skein.toml": f'[store]\nurl = "{URL}"\n',
        "steps/s.py": STEPS,
        "flows/f.skein": "FLOW: f\n  THEN work\n    AS [one]\n  THEN work\n    AS [two]\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.chdir(tmp_path)
    MemoryStore.roots.pop(URL, None)
    return MemoryStore.root(URL)


def test_run(store: MemoryRoot, capsys: pytest.CaptureFixture[str]) -> None:
    store.fail_next_put = "engine.lock"
    assert main(["run", "flows/f.skein"]) == 4
    assert SAID in capsys.readouterr().out


def test_run_with_json(store: MemoryRoot, capsys: pytest.CaptureFixture[str]) -> None:
    store.fail_next_put = "engine.lock"
    assert main(["run", "flows/f.skein", "--json"]) == 4
    printed = capsys.readouterr()
    assert SAID in printed.err
    assert SAID in json.loads(printed.out)["failure"]["message"]


def test_step(store: MemoryRoot, capsys: pytest.CaptureFixture[str]) -> None:
    store.fail_next_put = "engine.lock"
    assert main(["step", "THEN work"]) == 4
    assert SAID in capsys.readouterr().out


def test_resume(store: MemoryRoot, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "flows/f.skein", "--to", "one"]) == 3
    capsys.readouterr()
    store.fail_next_put = "engine.lock"
    assert main(["resume", "last"]) == 4
    assert SAID in capsys.readouterr().out


def test_rerun(store: MemoryRoot, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "flows/f.skein"]) == 0
    capsys.readouterr()
    store.fail_next_put = "engine.lock"
    assert main(["rerun", "last", "--from", "two"]) == 4
    assert SAID in capsys.readouterr().out
    store.fail_next_put = "/steps/"  # the copy of the start of the old run
    assert main(["rerun", "last", "--from", "two"]) == 4
    printed = capsys.readouterr().out
    assert "cannot be copied: memory://refused refused" in printed


def test_a_secret_in_the_reason_is_masked(
    store: MemoryRoot, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("skein.api.stores.Stores.store_secrets", lambda self: ["refused"])
    store.fail_next_put = "engine.lock"
    assert main(["run", "flows/f.skein"]) == 4
    printed = capsys.readouterr().out
    assert "cannot take the lock" in printed and "refused" not in printed
