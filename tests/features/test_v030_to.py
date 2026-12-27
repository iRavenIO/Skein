"""Stage 14, T14.2: `skein run --to` and `skein resume --to` (docs/21)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from tests.support.v021 import journal, project, write

THREE = (
    "  THEN work {input.a}\n    AS [one]\n"  # line 2
    "  THEN work {one.value}\n    AS [two]\n"  # line 4
    "  THEN work {two.value}\n    AS [three]\n"  # line 6
)


def skein(root: Path) -> Skein:
    return Skein(root, runs=root / "runs")


def jobs(run: Any) -> list[str]:
    """The step of every `run` attempt the run journaled, in order."""
    return [
        r["job"]["step"]
        for r in journal(run)
        if r["type"] == "attempt.started" and r["job_id"].split("/")[-2] == "run"
    ]


def run_json(run: Any) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((run.dir / "run.json").read_text())
    return loaded


def test_a_stop_pauses_after_the_line_and_resume_runs_the_rest(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    sk = skein(root)
    run = sk.run(path, {"a": "x"}, executor="inline", stop=Stop.to(4))
    assert (run.status, run.exit_status) == ("paused", 3), run.explain()
    assert run.stopped == {"line": 4, "key": "two", "by": "to"}
    data = run_json(run)
    assert data["stopped"] == {"line": 4, "key": "two", "by": "to"}
    assert "waiting" not in data
    assert data["controls"] == {"to": 4, "pause": False}
    paused = journal(run)[-1]
    assert paused["type"] == "run.paused" and paused["stop"] == data["stopped"]
    assert "waiting" not in paused
    assert len(jobs(run)) == 2

    done = sk.resume(str(run.id), executor="inline")
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert done.outputs("three") == {"value": "x"}
    assert len(jobs(done)) == 3  # one job per line in total
    data = run_json(done)
    assert "stopped" not in data and data["controls"] == {"to": None, "pause": False}


def test_every_run_records_its_controls(tmp_path: Path) -> None:
    root = project(tmp_path)
    run = skein(root).run(write(root, THREE), {"a": "x"}, executor="inline")
    assert run.status == "passed" and run.stopped is None
    assert run_json(run)["controls"] == {"to": None, "pause": False}


def test_a_stop_inside_a_called_scenario(tmp_path: Path) -> None:
    root = project(tmp_path)
    body = (
        "  RUN [Inner]\n"  # line 2
        "  THEN work {input.a}\n    AS [later]\n"  # line 3
        "\n  SCENARIO: Inner\n"  # line 6
        "    THEN work {input.a}\n      AS [first]\n"  # line 7
        "    THEN work {first.value}\n      AS [second]\n"  # line 9
    )
    sk = skein(root)
    run = sk.run(write(root, body), {"a": "x"}, executor="inline", stop=Stop.to(7))
    assert run.stopped == {"line": 7, "key": "inner.first", "by": "to"}, run.explain()
    done = sk.resume(str(run.id), executor="inline")
    assert done.status == "passed", done.explain()
    assert len(jobs(done)) == 3  # line 7 is not run again
    assert done.outputs("later") == {"value": "x"}


OUTLINE = (
    "  RUN [Each item]\n    AS [passes]\n"  # line 2
    "\n  SCENARIO OUTLINE: Each item\n"  # line 5
    "    THEN work {item}\n      AS [echoed]\n"  # line 6
    "    RETURN {echoed.value}\n"  # line 8
    "\n    PER [item] IN {input.items}\n"
)


def test_a_stop_inside_an_outline_stops_in_pass_one_and_resume_runs_every_pass(
    tmp_path: Path,
) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(
        write(root, OUTLINE), {"items": ["a", "b", "c"]}, executor="inline", stop=Stop.to(6)
    )
    assert run.stopped == {"line": 6, "key": "each_item.echoed", "by": "to"}, run.explain()
    assert len(jobs(run)) == 1
    done = sk.resume(str(run.id), executor="inline")
    assert done.status == "passed", done.explain()
    assert done.outputs("passes")["results"] == ["a", "b", "c"]
    assert len(jobs(done)) == 3


def test_a_stop_on_the_run_line_of_an_outline_comes_after_every_pass(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, OUTLINE), {"items": ["a", "b"]}, executor="inline", stop=Stop.to(2))
    assert run.stopped == {"line": 2, "key": "passes", "by": "to"}, run.explain()
    assert len(jobs(run)) == 2
    done = sk.resume(str(run.id), executor="inline")
    assert done.status == "passed" and done.outputs("passes")["results"] == ["a", "b"]


def test_a_stop_on_a_failed_line_runs_its_route_after_resume(tmp_path: Path) -> None:
    root = project(tmp_path)
    body = (
        "  THEN work {input.a}\n"  # line 2
        "    AS [bad]\n"
        "    ON [failed]\n      GO to [Recover]\n"
        "\n  SCENARIO: Recover\n"  # line 7
        "    THEN work fixed\n      AS [fixed]\n"  # line 8
    )
    sk = skein(root)
    run = sk.run(write(root, body), {"a": "bad one"}, executor="inline", stop=Stop.to(2))
    assert run.stopped == {"line": 2, "key": "bad", "by": "to"}, run.explain()
    assert run.path == ("(root)",)
    done = sk.resume(str(run.id), executor="inline")
    assert done.status == "passed", done.explain()
    assert done.path == ("(root)", "Recover")
    assert done.outputs("recover.fixed") == {"value": "fixed"}


def test_a_dry_run_stops_the_same_way_and_resume_keeps_it_dry(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = skein(root)
    run = sk.run(write(root, THREE), {"a": "x"}, executor="inline", dry_run=True, stop=Stop.to(2))
    assert run.stopped == {"line": 2, "key": "one", "by": "to"}, run.explain()
    assert run_json(run)["dry_run"] is True
    done = sk.resume(str(run.id), executor="inline")
    assert done.status == "passed", done.explain()
    assert run_json(done)["dry_run"] is True


def test_a_stopped_run_is_listed_and_resumed_like_any_paused_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--input", "a=x", "--to", "two"]) == 3
    out = capsys.readouterr().out
    run_id = next(p.name for p in (root / ".runs").iterdir() if (p / "run.json").is_file())
    assert f"stopped after line 4 [two]; continue: skein resume {run_id}" in out
    assert main(["runs", "--status", "paused"]) == 0
    assert run_id in capsys.readouterr().out
    assert main(["resume", "--paused"]) == 0
    assert json.loads((root / ".runs" / run_id / "run.json").read_text())["status"] == "passed"


def test_a_stop_on_a_line_that_does_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    body = (
        "  WHEN the code is 2\n"  # line 2
        "    ON [two]\n      GO to [Other]\n"
        "  THEN work never\n    AS [never]\n"  # line 5
        "\n  SCENARIO: Other\n"
        "    THEN work other\n      AS [elsewhere]\n"
    )
    path = write(root, body)
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--to", "5"]) == 0
    out = capsys.readouterr().out
    assert "line 5 did not run" in out
    assert "stopped after" not in out


def test_resume_to_a_later_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--input", "a=x", "--to", "2"]) == 3
    run_id = next(p.name for p in (root / ".runs").iterdir() if (p / "run.json").is_file())
    capsys.readouterr()
    assert main(["resume", run_id, "--to", "three"]) == 3
    assert f"stopped after line 6 [three]; continue: skein resume {run_id}" in (
        capsys.readouterr().out
    )
    assert main(["resume", run_id]) == 0


def test_resume_to_a_line_that_is_not_a_stop_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--input", "a=x", "--to", "2"]) == 3
    run_id = next(p.name for p in (root / ".runs").iterdir() if (p / "run.json").is_file())
    assert main(["resume", run_id, "--to", "nothing"]) == 2
    assert "the stop matches no line" in capsys.readouterr().err


def test_run_to_an_unknown_line_exits_2_and_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    path = write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(path), "--input", "a=x", "--to", "99"]) == 2
    assert "the stop matches no line" in capsys.readouterr().err
    assert not (root / ".runs").exists() or not any((root / ".runs").iterdir())


def test_to_with_all_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    write(root, THREE)
    monkeypatch.chdir(root)
    assert main(["run", str(root / "flows"), "--all", "--to", "2"]) == 2
    assert "--all" in capsys.readouterr().err


@pytest.mark.own_executor
def test_a_run_folder_of_0_2_2_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run made by skein 0.2.2 (paused by a WAIT line; run.json without `controls` or
    `stopped`, plan.json without line hashes) resumes as before."""
    data = Path(__file__).parents[1] / "data/run-0.2.2/project"
    root = tmp_path / "project"
    shutil.copytree(data, root)
    folder = next((root / "runs").iterdir())
    old_root = json.loads((folder / "run.json").read_text())["feature"].removesuffix(
        "/features/test.feature"
    )
    assert main(["migrate", "flow", str(root)]) == 0  # the step to 0.6.0
    # Step ids name the step module by a hash of its path: map them to the new place too.
    moved_plan = Skein(root).plan(root / "flows/test.skein", {"a": "x"}).plan
    assert moved_plan is not None
    new_ids = {
        line.step_id.split(":")[1]: line.step_id for line in moved_plan.lines if line.step_id
    }
    old_plan = json.loads((folder / "plan.json").read_text())
    renames = {
        line["step_id"]: new_ids[line["step_id"].split(":")[1]]
        for line in old_plan["lines"]
        if line["step_id"]
    }
    for name in ("run.json", "plan.json", "journal.jsonl"):
        file = folder / name
        text = file.read_text().replace(old_root, str(root))
        for before, after in renames.items():
            text = text.replace(before, after)
        file.write_text(text)
    # The plan hash covers the feature's path: give the journal the hash skein 0.2.2 would
    # have written here. (test_stops checks that the hash of the old plan is unchanged.)
    from skein.model.plan import Plan, plan_hash
    from skein.model.serialize import from_json

    moved = plan_hash(from_json(Plan, json.loads((folder / "plan.json").read_text())))
    records = [json.loads(x) for x in (folder / "journal.jsonl").read_text().splitlines()]
    records[0]["plan_hash"] = moved
    (folder / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    run_data = json.loads((folder / "run.json").read_text())
    assert "controls" not in run_data and "stopped" not in run_data

    monkeypatch.setenv("SKEIN_TEST_FLAG", "1")
    sk = Skein(root, runs=root / "runs", settings={"services.log.dir": str(tmp_path / "logs")})
    done = sk.resume(folder.name, executor="inline")
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert done.outputs("two") == {"value": "x"}
