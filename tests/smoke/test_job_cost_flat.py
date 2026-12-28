"""A job costs the same in a run of 400 passes as in a run of one."""

import dataclasses
import json
import time
from pathlib import Path
from statistics import mean

import pytest

from skein import Skein
from skein.executors.local import LocalExecutor
from skein.model.job import RunInfo, StepJob
from skein.model.serialize import from_json

pytestmark = pytest.mark.speed

PASSES = 400
ROUNDS = 25

STEPS = '''from skein import Result, then


@then("touch {n:int}")
def touch(ctx, n):
    """Do nothing."""
    return Result(0)
'''

FEATURE = """FLOW: Flat
  RUN [Touch all]

  SCENARIO OUTLINE: Touch all
    THEN touch {n}

    PER [n] IN {input.items}
"""


class Repeated:
    """The last job of a run of `passes` passes, run again and again by the local executor."""

    def __init__(self, root: Path, passes: int) -> None:
        run = Skein(root).run("flows/flat.skein", {"items": list(range(passes))}, executor="inline")
        assert run.status == "passed", run.explain()
        assert run.dir is not None
        assert len(list(run.dir.glob("steps/*/attempt-1/job.json"))) == passes
        newest = max(run.dir.glob("steps/*/attempt-1/job.json"))
        self.job = from_json(StepJob, json.loads(newest.read_text()))
        self.executor = LocalExecutor()
        self.executor.prepare(RunInfo(run.dir.name, str(root), f"file://{run.dir.parent}"))

    def seconds(self, number: int) -> float:
        # The folder a resumed run gives a second try of an attempt.
        options = {**self.job.options, "logdir": f"{self.job.options['logdir']}-r{number}"}
        self.executor.handles.clear()
        started = time.perf_counter()
        result = self.executor.wait(
            self.executor.submit(dataclasses.replace(self.job, options=options))
        )
        assert result.code == 0, result.message
        return time.perf_counter() - started


def test_a_job_costs_the_same_in_a_long_run(tmp_path: Path) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "flows").mkdir()
    (tmp_path / "flows/flat.skein").write_text(FEATURE)
    (tmp_path / "skein.toml").write_text("")
    short, long = Repeated(tmp_path, 1), Repeated(tmp_path, PASSES)
    # One job of each in turn, so other work on the machine slows both the same.
    times = [(short.seconds(n), long.seconds(n)) for n in range(1, ROUNDS + 1)]
    early = mean(early for early, _ in times)
    late = mean(late for _, late in times)
    line = f"a job takes {early:.3f} s after 1 pass and {late:.3f} s after {PASSES} passes"
    print(line)
    assert late <= 1.25 * early, f"speed limit missed: {line}"
