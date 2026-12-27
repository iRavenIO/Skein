"""Rows, Slice and Chunk in jobs and outputs (T11.1)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Chunk, File, Result, Rows, Slice
from skein.model.definitions import ParamDef, StepDef
from skein.model.job import StepJob
from skein.storage.store import DirectoryStore
from skein.worker.values import outputs, parameters

WORKDIR = "steps/0001-index/files"


def _step(**changes: Any) -> StepDef:
    data: dict[str, Any] = dict(
        id="m:s",
        keyword="Then",
        kind="task",
        pattern="p",
        description="d",
        params=(ParamDef("r", "rows"), ParamDef("s", "slice"), ParamDef("c", "chunk")),
    )
    data.update(changes)
    return StepDef(**data)


def _job(params: dict[str, Any]) -> StepJob:
    return StepJob(
        job_id="r/1/run/1",
        run_id="r",
        execution=1,
        attempt=1,
        phase="run",
        step="m:s",
        step_hash="h",
        params=params,
        inputs=[],
        error=None,
        drivers={},
        env={},
        secret_names=[],
        workdir=WORKDIR,
        timeout_s=1,
        dry_run=False,
    )


def _rows_json(root: str = "run", source: str = f"{WORKDIR}/rows.jsonl") -> dict[str, Any]:
    return {
        "$type": "Rows",
        "source": source,
        **({"root": root} if root else {}),
        "index": {"$file": f"{WORKDIR}/rows.offsets", "root": "run"},
        "count": 3,
        "format": "jsonl",
        "size": 30,
        "mtime_ns": 5,
        "sha256": "x",
        "header": [],
        "snapshot": True,
    }


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, DirectoryStore]:
    project = tmp_path / "project"
    (project / "data").mkdir(parents=True)
    (project / "data/talk.mp4").write_bytes(b"0123456789")
    run = tmp_path / "run"
    (run / WORKDIR).mkdir(parents=True)
    (run / WORKDIR / "rows.jsonl").write_text("{}\n{}\n{}\n")
    (run / WORKDIR / "rows.offsets").write_bytes(b"\0" * 32)
    return project, DirectoryStore(run)


def test_each_parameter_type_arrives_as_its_object(
    roots: tuple[Path, DirectoryStore],
) -> None:
    project, store = roots
    run = store.local_path("")
    rows = _rows_json()
    params = {
        "r": rows,
        "s": {"$type": "Slice", "rows": rows, "start": 1, "stop": 3},
        "c": {
            "$type": "Chunk",
            "source": "data/talk.mp4",
            "root": "project",
            "start": 0,
            "stop": 4,
            "size": 10,
            "mtime_ns": 1,
            "snapshot": False,
        },
    }
    args = parameters(_job(params), _step(), project, store)
    assert isinstance(args["r"], Rows)
    assert args["r"].source == str(run / WORKDIR / "rows.jsonl")
    assert args["r"].index == File(run / WORKDIR / "rows.offsets")
    assert isinstance(args["s"], Slice)
    assert (args["s"].rows, args["s"].start, args["s"].stop) == (args["r"], 1, 3)
    assert args["c"] == Chunk(str(project / "data/talk.mp4"), 0, 4, 10, 1, False)


def test_a_uri_source_stays_a_uri(roots: tuple[Path, DirectoryStore]) -> None:
    project, store = roots
    rows = _rows_json(root="", source="s3://bucket/tickets.csv")
    args = parameters(_job({"r": rows}), _step(), project, store)
    assert args["r"].source == "s3://bucket/tickets.csv"


@pytest.mark.parametrize(
    "value",
    [
        {**_rows_json(), "root": "elsewhere"},
        {**_rows_json(), "index": {"$file": f"{WORKDIR}/missing", "root": "run"}},
        {**_rows_json(), "index": f"{WORKDIR}/rows.offsets"},
        {"$type": "Slice", "rows": {"count": 1}, "start": 0, "stop": 1},
    ],
)
def test_a_broken_value_is_an_error(roots: tuple[Path, DirectoryStore], value: Any) -> None:
    project, store = roots
    with pytest.raises((ValueError, KeyError)):
        parameters(_job({"r": value}), _step(), project, store)


def _returned(rows: Rows, project: Path, store: DirectoryStore) -> dict[str, Any]:
    step = _step(params=(), outputs={"rows": "Rows"})
    data: dict[str, Any] = outputs(
        Result(0, outputs={"rows": rows}), step, _job({}), store, project
    )["rows"]
    return data


def _rows(source: str, index: Path) -> Rows:
    return Rows(source, File(index), 3, "jsonl", 30, 5, "x", [], True)


def test_a_rows_output_is_stored_with_relative_paths(roots: tuple[Path, DirectoryStore]) -> None:
    project, store = roots
    run = store.local_path("")
    index = run / WORKDIR / "rows.offsets"
    data = _returned(_rows(str(run / WORKDIR / "rows.jsonl"), index), project, store)
    assert data == _rows_json()
    json.dumps(data)
    in_project = _returned(_rows(str(project / "data/talk.mp4"), index), project, store)
    assert (in_project["source"], in_project["root"]) == ("data/talk.mp4", "project")
    uri = _returned(_rows("s3://b/k.csv", index), project, store)
    assert uri["source"] == "s3://b/k.csv" and "root" not in uri


def test_a_rows_output_may_have_its_source_outside_but_not_its_index(
    roots: tuple[Path, DirectoryStore], tmp_path: Path
) -> None:
    project, store = roots
    run = store.local_path("")
    (tmp_path / "outside.offsets").write_bytes(b"")
    with pytest.raises(ValueError, match="index"):
        _returned(
            _rows(str(run / WORKDIR / "rows.jsonl"), tmp_path / "outside.offsets"), project, store
        )
    found = _returned(_rows("/elsewhere/data.csv", run / WORKDIR / "rows.offsets"), project, store)
    assert (found["source"], found["root"]) == ("/elsewhere/data.csv", "abs")
