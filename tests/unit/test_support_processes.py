"""`tests.support.processes`: no process of a project works on after
the test stopped it (R18)."""

import subprocess
import sys
import time
from pathlib import Path

from tests.support.processes import pids_of, stop_all

LATE = """import os, sys, time
time.sleep(0.3)
work = "import sys, time; time.sleep(0.3); open(sys.argv[1], 'w').write('late')"
os.execv(sys.executable, [sys.executable, "-c", work, sys.argv[1], "skein." + "worker"])
"""


def test_a_process_that_becomes_a_worker_is_stopped_too(tmp_path: Path) -> None:
    """The engine died between the start of a process and the start of its program."""
    result = tmp_path / "result.json"
    process = subprocess.Popen([sys.executable, "-c", LATE, str(result)])
    while process.pid not in pids_of(tmp_path):
        assert process.poll() is None
        time.sleep(0.01)
    stop_all(tmp_path)
    assert process.poll() is not None and pids_of(tmp_path) == []
    time.sleep(0.7)
    assert not result.exists()


def test_another_project_goes_on(tmp_path: Path) -> None:
    nap = [sys.executable, "-c", "import time; time.sleep(30)"]
    process = subprocess.Popen([*nap, f"{tmp_path}-other/x"])
    try:
        stop_all(tmp_path)
        assert process.poll() is None
    finally:
        process.kill()
        process.wait()
