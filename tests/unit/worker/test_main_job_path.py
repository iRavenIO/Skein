import json
from pathlib import Path

import pytest

from skein.worker import __main__ as worker
from tests.unit.worker.test_main import TOKEN, setup

JOB = "steps/0001-echo/attempt-1/job.json"


def arguments(project: Path, root: Path, *more: str) -> list[str]:
    return ["run-1/1/run/1", "--project", str(project), "--store", f"file://{root}", *more]


@pytest.fixture(autouse=True)
def token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_TOKEN", TOKEN)


def test_with_job_the_run_folder_is_not_searched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, store, _ = setup(tmp_path)

    def search(*args: object) -> str:
        raise AssertionError("find_job must not run")

    monkeypatch.setattr(worker, "find_job", search)
    assert worker.main(arguments(project, tmp_path / "runs", "--job", JOB)) == 0
    result = json.loads(store.read_bytes("steps/0001-echo/attempt-1/result.json"))
    assert result["code"] == 0


def test_a_job_file_with_another_id_ends_with_status_4(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project, store, _ = setup(tmp_path)
    data = json.loads(store.read_bytes(JOB))
    data["job_id"] = "run-1/2/run/1"
    store.write_bytes(JOB, json.dumps(data).encode())
    assert worker.main(arguments(project, tmp_path / "runs", "--job", JOB)) == 4
    message = capsys.readouterr().err
    assert "run-1/2/run/1" in message and "run-1/1/run/1" in message and JOB in message
    assert not store.exists("steps/0001-echo/attempt-1/result.json")


def test_without_job_the_search_still_finds_it(tmp_path: Path) -> None:
    project, store, _ = setup(tmp_path)
    assert worker.main(arguments(project, tmp_path / "runs")) == 0
    assert store.exists("steps/0001-echo/attempt-1/result.json")
