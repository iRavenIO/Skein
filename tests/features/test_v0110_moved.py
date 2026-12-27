"""A stopped run goes on in the same project at another path, such as the checkout of the next
job of a CI (D112)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.results import Run
from skein.model.controls import Stop
from skein.testing.stores import MemoryStore

URL = "memory://moved"
STEPS = """from skein import File, Result, then


@then("read {data:file}", outputs={"text": str})
def read(ctx, data: File):
    \"\"\"Read a file.\"\"\"
    return Result(0, outputs={"text": data.path.read_text()})


@then("double {word}", outputs={"twice": str})
def double(ctx, word):
    \"\"\"Say it twice.\"\"\"
    return Result(0, outputs={"twice": word + word})
"""
FLOW = """FLOW: f
  THEN read {input.data}
    AS [first]
  RUN [Words]
    AS [words]
  THEN double {first.text}
    AS [final]
  RETURN {final.twice}

  SCENARIO OUTLINE: Words
    THEN double {word}
      AS [one]
    RETURN {one.twice}
    PER [word] IN {input.words}
"""


@pytest.fixture(params=["folder", "store"])
def toml(request: pytest.FixtureRequest) -> Iterator[str]:
    MemoryStore.roots.pop(URL, None)
    yield "" if request.param == "folder" else f'[store]\nurl = "{URL}"\n'
    MemoryStore.roots.pop(URL, None)


def project(root: Path, toml: str) -> Path:
    files = {"skein.toml": toml, "steps/s.py": STEPS, "flows/f.skein": FLOW, "data/a.txt": "a"}
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def inputs() -> dict[str, Any]:
    return {"data": "data/a.txt", "words": ["x", "y"]}


def paused(root: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    monkeypatch.chdir(root)
    run = Skein(".").run("flows/f.skein", inputs(), stop=Stop.to(2))
    assert run.status == "paused", run.explain()
    return run


def moved(first: Path, name: str, toml: str) -> Path:
    """The project and its runs in another folder; with a remote store, without its runs."""
    other = first.parent / name
    ignore = shutil.ignore_patterns(".runs", ".logs") if toml else None
    shutil.copytree(first, other, ignore=ignore)
    shutil.rmtree(first)
    return other


def context(run: Run) -> dict[str, Any]:
    assert run.dir is not None
    data = json.loads((run.dir / "context/root.json").read_text())
    return dict(json.loads(json.dumps(data).replace(str(run.id), "RUN")))


def test_the_project_at_another_path(
    tmp_path: Path, toml: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path / "whole", toml)
    monkeypatch.chdir(root)
    whole = Skein(".").run("flows/f.skein", inputs())
    assert whole.status == "passed", whole.explain()
    expected = context(whole)
    first = project(tmp_path / "first", toml)
    run = paused(first, monkeypatch)
    assert run.id is not None
    monkeypatch.chdir(tmp_path)
    second = moved(first, "second", toml)
    monkeypatch.chdir(second)
    on = Skein(".").resume(run.id, stop=Stop.to(4))
    assert on.status == "paused", (on.problems, on.explain())
    monkeypatch.chdir(tmp_path)
    third = moved(second, "third", toml)  # and once more: the names stay those of the first
    monkeypatch.chdir(third)
    done = Skein(".").resume(run.id)
    assert done.status == "passed", (done.problems, done.explain())
    assert context(done) == expected


def test_a_changed_step_is_still_refused(
    tmp_path: Path, toml: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = project(tmp_path / "first", toml)
    run = paused(first, monkeypatch)
    assert run.id is not None
    monkeypatch.chdir(tmp_path)
    second = moved(first, "second", toml)
    steps = second / "steps/s.py"
    steps.write_text(steps.read_text().replace('@then("double {word}"', '@then("twice {word}"'))
    flow = second / "flows/f.skein"
    flow.write_text(flow.read_text().replace("THEN double", "THEN twice"))
    monkeypatch.chdir(second)
    answer = Skein(".").resume(run.id)
    assert [p.code for p in answer.problems] == ["R003"], answer.explain()


def test_an_older_run_goes_on_at_its_own_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run of 0.9 or 0.10 in a folder store has no `origin` in its run.json."""
    run = paused(project(tmp_path / "first", ""), monkeypatch)
    assert run.id is not None
    assert run.dir is not None
    data = json.loads((run.dir / "run.json").read_text())
    data.pop("origin", None)
    (run.dir / "run.json").write_text(json.dumps(data))
    done = Skein(".").resume(run.id)
    assert done.status == "passed", (done.problems, done.explain())
