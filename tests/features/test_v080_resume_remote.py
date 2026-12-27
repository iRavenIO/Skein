"""`skein resume` of a run that is only in the store: on another machine, or in a new folder
(docs/03 §7, docs/16 · Resume on another machine)."""

from __future__ import annotations

import json
import shutil
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.results import Run
from skein.cli import main
from skein.model.controls import Stop
from skein.testing.stores import MemoryRoot, MemoryStore

pytestmark = pytest.mark.own_executor  # where a line runs is what these tests are about

URL = "memory://resume"
TOML = f"""[store]
url = "{URL}"
[executors]
order = ["near", "far"]
[executors.near]
type = "local"
[executors.far]
type = "remote-test"
offers = ["gpu"]
"""
STEPS = '''import time

from skein import File, Result, then


@then("read {data:file}", outputs={"text": str})
def read(ctx, data: File):
    """Read a file."""
    return Result(0, outputs={"text": data.path.read_text()})


@then("double {word}", outputs={"twice": str})
def double(ctx, word):
    """Say it twice."""
    return Result(0, outputs={"twice": word + word})


@then("count to {n:int} in {log}", outputs={"n": int})
def slow(ctx, n, log):
    """A job that takes a while."""
    with open(log, "a") as stream:
        stream.write("ran\\n")
    for _ in range(n):
        time.sleep(0.1)
    return Result(0, outputs={"n": n})
'''
FLOW = """FLOW: f
  THEN read {input.data}
    REQUIRES [gpu]
    AS [first]
  RUN [Words]
    AS [words]
  THEN double {first.text}
    AS [final]
  RETURN {final.twice}

  SCENARIO OUTLINE: Words
    THEN double {word}
      REQUIRES [gpu]
      AS [one]
    RETURN {one.twice}
    PER [word] IN {input.words}
"""


class Killed(BaseException):
    """The engine is gone: from now on nothing of it reaches the store."""


class Mortal:
    """Lets the engine die at one write to the store. Its workers are other processes."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.points: list[str] = []  # what each write of the engine was
        self.at: tuple[str, bool] | None = None  # the write, and whether it still happens
        self.dead = False
        put, delete, mortal = MemoryRoot.put, MemoryRoot.delete, self
        engine = threading.current_thread()

        def dying_put(root: MemoryRoot, key: str, data: bytes, *, if_absent: bool = False) -> bool:
            if threading.current_thread() is not engine:
                return put(root, key, data, if_absent=if_absent)
            if mortal.dead:
                raise Killed
            point = _point(key, data)
            mortal.points.append(point)
            if mortal.at is not None and mortal.at[0] == point:
                mortal.dead = True
                if mortal.at[1]:
                    put(root, key, data, if_absent=if_absent)
                raise Killed
            return put(root, key, data, if_absent=if_absent)

        def dying_delete(root: MemoryRoot, key: str) -> None:
            if mortal.dead and threading.current_thread() is engine:
                raise Killed
            delete(root, key)

        monkeypatch.setattr(MemoryRoot, "put", dying_put)
        monkeypatch.setattr(MemoryRoot, "delete", dying_delete)


def _point(key: str, data: bytes) -> str:
    """The kind of a write: for a part of the journal, what it says."""
    parts = key.split("/")
    if "journal" in key:
        return "+".join(json.loads(line)["type"] for line in data.splitlines())
    if parts[0] in ("inputs", "snapshots"):
        return parts[0]
    if parts[1] == "steps":
        return "/".join(["steps", *parts[3:]])
    return "/".join(parts[1:])


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MemoryRoot]:
    MemoryStore.roots.pop(URL, None)
    root = tmp_path / "project"
    for name, text in {"skein.toml": TOML, "steps/s.py": STEPS, "flows/f.skein": FLOW}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (tmp_path / "words.txt").write_text("a")
    monkeypatch.chdir(root)
    yield MemoryStore.root(URL)
    MemoryStore.roots.pop(URL, None)


def inputs(tmp_path: Path) -> dict[str, Any]:
    return {"data": str(tmp_path / "words.txt"), "words": ["x", "y"]}


def elsewhere(tmp_path: Path, name: str) -> Path:
    """The project on another machine: without its runs."""
    other = tmp_path / name
    shutil.copytree(tmp_path / "project", other, ignore=shutil.ignore_patterns(".runs", ".logs"))
    return other


def free(remote: MemoryRoot) -> str:
    """The id of the run whose engine died, after its lock is too old."""
    [run_id] = {key.split("/")[0] for key in remote.objects if key.endswith("/run.json")}
    remote.objects.pop(f"{run_id}/engine.lock", None)
    return run_id


def ended(remote: MemoryRoot, run: Run) -> dict[str, Any]:
    """What a run left: its context, without what differs between two runs of a flow."""
    context = json.loads(remote.objects[f"{run.id}/context/root.json"])
    context.pop("run_id", None)
    data = json.loads(remote.objects[f"{run.id}/run.json"])
    kept = {name: data.get(name) for name in ("status", "exit_status", "path", "returned")}
    text = json.dumps({"context": context, "run": kept}, sort_keys=True)
    return dict(json.loads(text.replace(str(run.id), "RUN")))


def test_the_engine_dies_at_any_point(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mortal = Mortal(monkeypatch)
    whole = Skein(".").run("flows/f.skein", inputs(tmp_path))
    assert whole.status == "passed", whole.explain()
    expected = ended(remote, whole)
    points = list(dict.fromkeys(mortal.points))
    begun = next(n for n, point in enumerate(points) if "run.started" in point)
    assert {"run.json", "context/root.json"} < set(points[begun:]) and len(points) > 8
    resumed = 0
    for number, point in enumerate(points[begun:]):
        for written in (False, True):
            remote.objects.clear()
            mortal.at, mortal.dead = (point, written), False
            with pytest.raises(Killed):
                Skein(".").run("flows/f.skein", inputs(tmp_path))
            mortal.at, mortal.dead = None, False
            there = any("/journal/" in key for key in remote.objects)
            if not there or not any(key.endswith("/run.json") for key in remote.objects):
                continue  # nothing of the run was in the store yet
            run_id = free(remote)
            other = elsewhere(tmp_path, f"other-{number}-{written}")
            over = json.loads(remote.objects[f"{run_id}/run.json"])["status"] == "passed"
            run = Skein(other).resume(run_id)
            if over:  # the engine died after its last word about the run
                assert [p.code for p in run.problems] == ["R003"], (point, written)
                assert ended(remote, run) == expected, (point, written)
                continue
            assert run.status == "passed", (point, written, run.problems, run.explain())
            assert ended(remote, run) == expected, (point, written)
            resumed += 1
    assert resumed > 10


def paused(tmp_path: Path) -> Run:
    run = Skein(".").run("flows/f.skein", inputs(tmp_path), stop=Stop.to(2))
    assert run.status == "paused", run.explain()
    return run


def test_an_input_that_is_only_in_the_store(remote: MemoryRoot, tmp_path: Path) -> None:
    run = paused(tmp_path)
    other = elsewhere(tmp_path, "other")
    shutil.rmtree(tmp_path / "project")
    (tmp_path / "words.txt").unlink()
    done = Skein(other).resume(str(run.id))
    assert (done.status, done.exit_status) == ("passed", 0), (done.problems, done.explain())
    assert "inputs_changed" not in json.loads(remote.objects[f"{run.id}/run.json"])


def test_an_input_of_the_project_that_changed(remote: MemoryRoot, tmp_path: Path) -> None:
    (tmp_path / "project/data").mkdir()
    (tmp_path / "project/data/w.txt").write_text("a")
    given = {**inputs(tmp_path), "data": "data/w.txt"}
    run = Skein(".").run("flows/f.skein", given, stop=Stop.to(2))
    same, other = elsewhere(tmp_path, "same"), elsewhere(tmp_path, "other")
    kept = dict(remote.objects)
    assert Skein(same).resume(str(run.id)).status == "passed"
    remote.objects.clear()
    remote.objects.update(kept)
    (other / "data/w.txt").write_text("other")
    done = Skein(other).resume(str(run.id))
    assert done.failure is not None and done.failure.reason == "input_changed"


def test_a_job_that_still_runs_is_found_there(
    remote: MemoryRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log.txt"
    (tmp_path / "project/flows/f.skein").write_text(
        f"FLOW: f\n  THEN count to 30 in {log}\n    REQUIRES [gpu]\n    AS [slow]\n"
    )
    from skein.testing.remote_executor import RemoteTestExecutor

    def die(self: RemoteTestExecutor, handles: Any, timeout_s: float | None = None) -> Any:
        until = time.monotonic() + 30
        while not log.exists() and time.monotonic() < until:
            time.sleep(0.05)
        mortal.dead = True
        raise Killed

    mortal = Mortal(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(RemoteTestExecutor, "wait_any", die)
        patch.setattr(RemoteTestExecutor, "cancel", lambda self, handle: None)
        with pytest.raises(Killed):
            Skein(".").run("flows/f.skein")
    mortal.dead = False
    done = Skein(elsewhere(tmp_path, "other")).resume(free(remote))
    assert done.status == "passed", done.explain()
    assert log.read_text() == "ran\n"  # it was not started again


def test_the_resuming_engine_as_a_job(remote: MemoryRoot, tmp_path: Path) -> None:
    whole = Skein(".").run("flows/f.skein", inputs(tmp_path))
    expected = ended(remote, whole)
    run = paused(tmp_path)
    other = elsewhere(tmp_path, "other")
    done = Skein(other).resume(str(run.id), on="far", follow=True)
    assert (done.status, done.exit_status) == ("passed", 0), (done.problems, done.explain())
    assert ended(remote, done) == expected
    assert json.loads(remote.objects[f"{run.id}/run.json"])["on"] == "far"


def test_a_run_whose_engine_was_a_job_goes_on_here(remote: MemoryRoot, tmp_path: Path) -> None:
    whole = Skein(".").run("flows/f.skein", inputs(tmp_path))
    run = Skein(".").run("flows/f.skein", inputs(tmp_path), on="far", follow=True, stop=Stop.to(2))
    assert run.status == "paused", (run.problems, run.explain())
    done = Skein(".").resume(str(run.id))
    assert done.status == "passed", (done.problems, done.explain())
    assert ended(remote, done) == ended(remote, whole)


def test_the_command(
    remote: MemoryRoot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run = paused(tmp_path)
    monkeypatch.chdir(elsewhere(tmp_path, "other"))
    assert main(["resume", str(run.id), "--wait"]) == 2
    assert "--on" in capsys.readouterr().err
    assert main(["resume", str(run.id), "--to", "final"]) == 3
    assert main(["resume", str(run.id), "--on", "far", "--wait"]) == 0


def test_a_run_that_did_not_begin(remote: MemoryRoot) -> None:
    state = {"id": "r1", "feature": "flows/f.skein", "status": "submitted", "on": "far"}
    remote.objects["r1/run.json"] = json.dumps(state).encode()
    [problem] = Skein(".").resume("r1").problems
    assert problem.code == "R006" and "has not begun on far" in problem.message
    [problem] = Skein(".").resume("r2").problems
    assert problem.code == "R001"


def test_a_second_engine_is_refused_while_the_first_works(
    remote: MemoryRoot, tmp_path: Path
) -> None:
    from datetime import UTC, datetime

    run = paused(tmp_path)
    lock = {"engine": "another", "renewed": datetime.now(UTC).isoformat()}
    remote.objects[f"{run.id}/engine.lock"] = json.dumps(lock).encode()
    for on in (None, "far"):
        [problem] = Skein(elsewhere(tmp_path, f"to-{on}")).resume(str(run.id), on=on).problems
        assert problem.code == "R002"
