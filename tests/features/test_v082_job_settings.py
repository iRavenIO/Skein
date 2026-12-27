"""Every job has the settings it runs with (docs/16 · Executor instances, rule 3; R14)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein

TOML = """[executors.box]
type = "local"
offers = ["container", "size:large"]
options = { note = "of the instance" }

[executors.box.tags."size:large"]
cpu = "4"
"""
STEPS = '''from skein import Result, Then, then, watch


@then("work")
def work(ctx):
    """Work."""
    return Result(0)


class Fail(Then):
    """Fail."""

    pattern = "fail"

    def run(self, ctx):
        return Result(1)

    def on_failure(self, ctx, error):
        return Result(0)


@then("read {row:str}")
def read(ctx, row):
    """Read a row."""
    return Result(0)


@watch("look", events=["step.before"])
def look(ctx, event):
    """Look."""
    return Result(0)
'''
NOTE = {"note": "of the instance"}
LARGE = {**NOTE, "cpu": "4"}


def jobs(root: Path, flow: str, **files: str) -> dict[str, list[dict[str, Any]]]:
    """The settings of the jobs of a run, by the name of their folder without its number."""
    for name, text in {
        "skein.toml": TOML,
        "steps/s.py": STEPS,
        "flows/f.skein": flow,
        **files,
    }.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    run = Skein(root).run("flows/f.skein")
    assert run.dir is not None and not run.problems, run.explain()
    found: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(run.dir.glob("steps/*/*/job.json")):
        name = path.parent.parent.name.partition("-")[2]
        found.setdefault(name, []).append(json.loads(path.read_text())["options"]["settings"])
    return found


def test_the_settings_of_the_tags_of_a_line(tmp_path: Path) -> None:
    found = jobs(
        tmp_path,
        "FLOW: Two lines\n\n"
        "  THEN work\n    AS [small]\n    REQUIRES [container]\n"
        "  THEN work\n    AS [large]\n    REQUIRES [container] AND [size:large]\n",
    )
    assert found == {"small": [NOTE], "large": [LARGE]}


def test_hooks_and_watchers_have_those_of_their_line(tmp_path: Path) -> None:
    found = jobs(
        tmp_path,
        "FLOW: f\n\n  BACKGROUND:\n    WATCH look\n      REQUIRES [size:large]\n\n"
        "  THEN fail\n    REQUIRES [size:large]\n",
    )
    assert found == {"look": [LARGE], "fail": [LARGE, LARGE]}


@pytest.mark.parametrize("requires", ["", "    REQUIRES [size:large]\n"])
def test_the_job_that_indexes_a_file_has_those_of_the_run_line(
    tmp_path: Path, requires: str
) -> None:
    toml = '\n[needs]\ndefault = ["size:large"]\n' if requires else ""
    found = jobs(
        tmp_path,
        "FLOW: f\n\n  RUN each row [Row]\n    AS [rows]\n\n"
        "  SCENARIO OUTLINE: Row\n    THEN read {row.name}\n      AS [read]\n"
        "    PER [row] IN {config.rows}\n",
        **{"rows.csv": "name\na\n", "skein.toml": TOML + toml + '\n[config]\nrows = "rows.csv"\n'},
    )
    expected = LARGE if requires else NOTE
    assert found == {"rows": [expected], "read": [expected]}


def test_the_record_of_a_scenario(tmp_path: Path) -> None:
    found = jobs(
        tmp_path,
        "FLOW: f\n\n  RUN it once [Work once]\n\n"
        "  SCENARIO: Work once\n    ONCE for {run.id}\n    THEN work\n",
    )
    assert found and all(own == NOTE for each in found.values() for own in each)
    assert sum(len(each) for each in found.values()) == 3
