"""T12.7: `skein config` and `skein list drivers` as a process."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.features.support import copy_sample
from tests.support.drivers import SECRET, VARIABLES, settings_project

pytestmark = pytest.mark.smoke

SKEIN = str(Path(sys.executable).parent / "skein")
REPO = str(Path(__file__).resolve().parents[2])


def skein(*args: str, cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith("SKEIN_")}
    base["PYTHONPATH"] = REPO  # the test driver lives in tests/support
    return subprocess.run(
        [SKEIN, *args],
        cwd=cwd,
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_config_on_the_sample_project_shows_the_log_service(tmp_path: Path) -> None:
    done = skein("config", cwd=copy_sample(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "services.log.dir = logs (default)" in done.stdout


def test_config_shows_a_secret_as_stars_and_never_the_value(tmp_path: Path) -> None:
    root = settings_project(tmp_path)
    done = skein("config", "notes", cwd=root, **VARIABLES)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "drivers.notes.token = *** (env)" in done.stdout
    assert SECRET not in done.stdout + done.stderr


def test_config_with_a_missing_setting_exits_2(tmp_path: Path) -> None:
    done = skein("config", "notes", cwd=settings_project(tmp_path))
    assert done.returncode == 2
    assert "drivers.notes.url = <missing> (missing)" in done.stdout


def test_config_json_and_list_drivers(tmp_path: Path) -> None:
    root = settings_project(tmp_path)
    done = skein("config", "--json", cwd=root, **VARIABLES)
    assert done.returncode == 0, done.stdout + done.stderr
    assert {"settings", "problems"} == set(json.loads(done.stdout))
    listing = skein("list", "drivers", cwd=root)
    assert listing.returncode == 0, listing.stdout + listing.stderr
    assert "  url: str, required: Where the notes live." in listing.stdout
