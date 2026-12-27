import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.unit.executors.test_local import STEPS, prepared


def test_the_command_names_the_store_the_access_and_the_folder_of_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skein import Skein

    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/probe.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    rt, job, executor = prepared(Skein(tmp_path), "talk")
    commands: list[list[str]] = []
    popen = subprocess.Popen

    def start(command: list[str], **options: Any) -> Any:
        commands.append(command)
        return popen(command, **options)

    monkeypatch.setattr(subprocess, "Popen", start)
    executor.wait(executor.submit(job))
    (command,) = commands
    folder = "steps/0001-talk/attempt-1"
    assert command[1:] == [
        "-m",
        "skein.worker",
        "--store",
        f"file://{rt.store.root.parent}",
        "--access",
        "direct",
        "--job",
        f"run-1/{folder}",
    ]
    assert json.loads(rt.store.read_bytes(f"{folder}/job.json"))["job_id"] == job.job_id
