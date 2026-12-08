import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.smoke.support import copy_processes

pytestmark = pytest.mark.smoke

SKEIN = str(Path(sys.executable).parent / "skein")
TOKEN = "changeme-smoke-token-value"


def skein_run(project: Path, feature: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    done = subprocess.run(
        [SKEIN, "run", feature],
        cwd=project,
        env={**os.environ, "API_TOKEN": TOKEN},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    (folder,) = (project / ".runs").iterdir()
    return done, folder


def assert_nowhere(folder: Path, done: subprocess.CompletedProcess[str]) -> None:
    for path in folder.rglob("*"):
        if path.is_file():
            assert TOKEN.encode() not in path.read_bytes(), path
    assert TOKEN not in done.stdout and TOKEN not in done.stderr


def test_row_41_a_secret_in_a_log(tmp_path: Path) -> None:
    project = copy_processes(tmp_path)
    done, folder = skein_run(project, "features/log-token.feature")
    assert done.returncode == 0, done.stdout + done.stderr
    assert_nowhere(folder, done)
    log = (folder / "steps/0001-log_token/attempt-1/step.log").read_text()
    assert "stdout has ***" in log and "the log has ***" in log
    assert "log_token | the log has ***" in done.stdout


def test_row_42_a_secret_in_an_output(tmp_path: Path) -> None:
    project = copy_processes(tmp_path)
    done, folder = skein_run(project, "features/return-token.feature")
    assert done.returncode == 0, done.stdout + done.stderr
    assert_nowhere(folder, done)
    result = json.loads((folder / "steps/0001-return_token/attempt-1/result.json").read_text())
    assert result["outputs"] == {"echo": "token=***"}
    snapshots = [path.read_text() for path in (folder / "context").iterdir()]
    assert snapshots and all("token=***" in text for text in snapshots)
    assert "warning: return_token: an output contained a secret value" in done.stdout


PEM_LINES = ["MIIEvQIBADANBgkqhkiG9w0BAQEFAASC", "Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA=="]
PEM = "\n".join(["-----BEGIN KEY-----", *PEM_LINES, "-----END KEY-----"]) + "\n"


def test_a_multi_line_secret_printed_line_by_line_is_masked(tmp_path: Path) -> None:
    project = copy_processes(tmp_path)
    done = subprocess.run(
        [SKEIN, "run", "features/log-key.feature"],
        cwd=project,
        env={**os.environ, "KEY_PEM": PEM},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    (folder,) = (project / ".runs").iterdir()
    for line in PEM_LINES:
        assert line not in done.stdout and line not in done.stderr
        for path in folder.rglob("*"):
            if path.is_file():
                assert line.encode() not in path.read_bytes(), path
    log = (folder / "steps/0001-log_key/attempt-1/step.log").read_text()
    assert "log: ***" in log
