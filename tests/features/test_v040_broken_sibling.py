"""The worker loads only the file of the job's step; the planner loads every step file."""

import json
from pathlib import Path

from skein import Skein

A = '''from skein import Result, then


@then("say {text}", outputs={"text": str})
def say(ctx, text):
    """Say it."""
    return Result(0, outputs={"text": text})
'''

B = '''from skein import Result, then


@then("never used")
def never_used(ctx):
    """Do nothing."""
    return Result(0)
'''

FEATURE = """FLOW: Two files
  THEN say {input.a}
    AS [one]
  THEN say {one.text}
    AS [two]
"""


def project(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/a.py").write_text(A)
    (tmp_path / "steps/b.py").write_text(B)
    (tmp_path / "flows").mkdir()
    (tmp_path / "flows/f.skein").write_text(FEATURE)
    (tmp_path / "skein.toml").write_text("")
    return tmp_path


def test_row_76_a_file_broken_after_planning_does_not_stop_the_other_steps(tmp_path: Path) -> None:
    root = project(tmp_path)
    sk = Skein(root)  # loads the step files
    (root / "steps/b.py").write_text("def broken(:\n")
    run = sk.run("flows/f.skein", {"a": "hello"}, executor="local")
    assert run.status == "passed", run.explain()
    assert run.outputs("two") == {"text": "hello"}
    assert run.dir is not None
    job = json.loads((run.dir / "steps/0001-one/attempt-1/job.json").read_text())
    assert job["step_file"] == "steps/a.py"


def test_a_file_broken_before_planning_stops_the_run(tmp_path: Path) -> None:
    root = project(tmp_path)
    (root / "steps/b.py").write_text("def broken(:\n")
    run = Skein(root).run("flows/f.skein", {"a": "hello"}, executor="local")
    assert run.exit_status == 2
    assert [p.code for p in run.problems] == ["R002"]
    assert not (root / ".runs").exists()
