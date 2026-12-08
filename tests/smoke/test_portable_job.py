import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from skein import Skein
from tests.smoke.support import copy_processes

pytestmark = pytest.mark.smoke


def test_row_59_a_job_is_self_contained(tmp_path: Path) -> None:
    project = copy_processes(tmp_path)
    run = Skein(project).run(project / "features/report.feature")
    assert run.status == "passed", run.explain()
    assert run.outputs("count_lines") == {"lines": 2}

    assert run.dir is not None
    attempt = run.dir / "steps/0002-count_lines/attempt-1"
    job = json.loads((attempt / "job.json").read_text())
    assert job["phase"] == "run" and job["inputs"]
    assert any(isinstance(value, dict) and "$file" in value for value in job["params"].values()), (
        job["params"]
    )

    stores = tmp_path / "empty-store"
    copy = stores / job["run_id"]
    assert run.dir is not None
    target = copy / attempt.relative_to(run.dir) / "job.json"
    target.parent.mkdir(parents=True)
    shutil.copy2(attempt / "job.json", target)
    for path in job["inputs"]:
        source, destination = run.dir / path, copy / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, destination)
        else:
            shutil.copy2(source, destination)

    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "skein.worker",
            job["job_id"],
            "--project",
            str(project),
            "--store",
            f"file://{stores}",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert run.dir is not None
    again = json.loads((copy / attempt.relative_to(run.dir) / "result.json").read_text())
    original = json.loads((attempt / "result.json").read_text())
    assert again == original
