import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.features.support import copy_sample

pytestmark = pytest.mark.smoke

SKEIN = str(Path(sys.executable).parent / "skein")


def skein(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [SKEIN, *args], cwd=cwd, capture_output=True, text=True, timeout=120, check=False
    )


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    return copy_sample(tmp_path)


def run_folders(sample: Path) -> list[Path]:
    """The runs; `.cache` beside them is none."""
    found = (sample / ".runs").glob("[!.]*") if (sample / ".runs").exists() else []
    return sorted(found)


def test_the_readiness_feature_passes(sample: Path) -> None:
    done = skein(
        "run",
        "flows/readiness.skein",
        "--driver",
        "model=fake:fixtures/model.yaml",
        cwd=sample,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    (folder,) = run_folders(sample)
    assert json.loads((folder / "run.json").read_text())["status"] == "passed"
    assert "score | " in done.stdout or "line 4:" in done.stdout
    assert "Run passed (exit status 0)" in done.stdout
    assert f"folder: {folder}" in done.stdout


def test_an_invalid_feature_gives_2(sample: Path) -> None:
    (sample / "flows/broken.skein").write_text(
        "FLOW: Broken\n  SCENARIO: Main\n    THEN do something nobody wrote\n"
    )
    done = skein("run", "flows/broken.skein", cwd=sample)
    assert done.returncode == 2
    assert "do something nobody wrote" in done.stderr
    assert run_folders(sample) == []


def test_a_failing_feature_gives_1(sample: Path) -> None:
    done = skein("run", "flows/failure-demo.skein", cwd=sample)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "Run failed (exit status 1)" in done.stdout


def test_a_folder_needs_all_and_gives_the_highest_status(sample: Path) -> None:
    folder = sample / "only"
    folder.mkdir()
    for name in ("readiness.skein", "failure-demo.skein"):
        (folder / name).write_text((sample / "flows" / name).read_text())
    assert skein("run", "only", cwd=sample).returncode == 2
    done = skein("run", "only", "--all", cwd=sample)
    assert done.returncode == 1, done.stdout + done.stderr
    assert len(run_folders(sample)) == 2


def test_inputs_from_text_and_files(sample: Path) -> None:
    (sample / "flows/echo.skein").write_text(
        "FLOW: Echo\n  SCENARIO: Main\n"
        "    THEN notify the channel {input.channel} about {input.text}\n"
    )
    (sample / "message.txt").write_text("from a file\n")
    done = skein(
        "run",
        "flows/echo.skein",
        "--input",
        "channel=ops",
        "--input",
        "text=@message.txt",
        cwd=sample,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    (folder,) = run_folders(sample)
    calls = (folder / "driver-state/chat/calls.jsonl").read_text()
    assert '"channel": "ops"' in calls and '"text": "from a file"' in calls
