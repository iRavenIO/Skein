"""The result cache: keys, the store layout, atomic writes (T13.13)."""

import dataclasses
import json
from pathlib import Path
from typing import Any

from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import Result
from skein.storage.store import DirectoryStore
from skein.worker import cache

STEP = StepDef("s:step", "Then", "task", "step", name="step", cache=True)


def job(params: dict[str, Any] | None = None, **fields: Any) -> StepJob:
    base = StepJob(
        "run-1/1/run/1",
        "run-1",
        1,
        1,
        "run",
        "s:step",
        "hash-1",
        params or {},
        [],
        None,
        {},
        {},
        [],
        "steps/0001-step/files",
        10.0,
        False,
        None,
        {"cache": True},
    )
    return dataclasses.replace(base, **fields)


def store(tmp_path: Path, run: str = "run-1") -> DirectoryStore:
    return DirectoryStore(tmp_path / "runs" / run)


def key(tmp_path: Path, step_job: StepJob) -> str:
    return cache.cache_key(step_job, STEP, tmp_path / "project", store(tmp_path))


def test_the_key_follows_the_step_the_parameters_and_the_non_secret_settings(
    tmp_path: Path,
) -> None:
    base = key(tmp_path, job({"text": "a"}))
    assert key(tmp_path, job({"text": "a"})) == base
    assert key(tmp_path, job({"text": "b"})) != base
    assert key(tmp_path, job({"text": "a"}, step_hash="hash-2")) != base
    driver = {"binding": "notes", "use": "x:Impl", "settings": {"url": "u"}, "secret_settings": {}}
    with_driver = key(tmp_path, job({"text": "a"}, drivers={"notes": driver}))
    assert with_driver != base
    other_url = {**driver, "settings": {"url": "v"}}
    assert key(tmp_path, job({"text": "a"}, drivers={"notes": other_url})) != with_driver
    other_binding = {**driver, "binding": "other"}
    assert key(tmp_path, job({"text": "a"}, drivers={"notes": other_binding})) != with_driver
    # The variable of a secret, and the options, are not in the key.
    secret = {**driver, "secret_settings": {"token": "SKEIN_TOKEN"}, "options": {"x": 1}}
    assert key(tmp_path, job({"text": "a"}, drivers={"notes": secret})) == with_driver


def test_the_key_follows_a_service_and_not_its_address(tmp_path: Path) -> None:
    served = {"use": "x:Server", "settings": {"model": "small"}}
    driver = {"binding": "m", "use": "x:Client", "settings": {"url": "u"}, "served": served}
    base = key(tmp_path, job(drivers={"m": driver}))
    moved = {**driver, "settings": {"url": "v"}}
    assert key(tmp_path, job(drivers={"m": moved})) == base
    larger = {**driver, "served": {**served, "settings": {"model": "large"}}}
    assert key(tmp_path, job(drivers={"m": larger})) != base


def test_a_file_counts_by_its_content_a_slice_by_its_rows_and_a_chunk_by_its_bytes(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.txt").write_text("same")
    (project / "b.txt").write_text("same")
    one = key(tmp_path, job({"f": {"$file": "a.txt", "root": "project"}}))
    two = key(tmp_path, job({"f": {"$file": "b.txt", "root": "project"}}))
    assert one == two
    (project / "b.txt").write_text("other")
    assert key(tmp_path, job({"f": {"$file": "b.txt", "root": "project"}})) != one
    (project / "c.bin").write_bytes(bytes(range(20)))
    chunk = {"$type": "Chunk", "source": "c.bin", "root": "project", "start": 0, "stop": 10}
    moved = {**chunk, "start": 5, "stop": 15, "size": 20}
    assert key(tmp_path, job({"c": chunk})) != key(tmp_path, job({"c": moved}))
    rows = {"$type": "Rows", "sha256": "x", "count": 3, "format": "csv", "header": ["a"]}
    sliced = {"$type": "Slice", "rows": rows, "start": 0, "stop": 1}
    assert key(tmp_path, job({"s": sliced})) != key(tmp_path, job({"s": {**sliced, "stop": 2}}))
    assert key(tmp_path, job({"r": rows})) != key(tmp_path, job({"r": {**rows, "sha256": "y"}}))


def test_save_and_lookup_use_the_documented_layout_and_copy_files(tmp_path: Path) -> None:
    first = store(tmp_path)
    work = first.local_path("steps/0001-step/files")
    work.mkdir(parents=True)
    (work / "out.txt").write_text("data")
    outputs = {"n": 1, "file": {"$file": "steps/0001-step/files/out.txt", "root": "run"}}
    cache.save(first, "ab" + "c" * 62, job(), Result(0, outputs=outputs))
    folder = tmp_path / "runs/.cache/ab" / ("ab" + "c" * 62)
    assert sorted(p.name for p in folder.iterdir()) == ["files", "result.json"]
    assert (folder / "files/out.txt").read_text() == "data"
    assert not list((tmp_path / "runs/.cache").glob("tmp-*"))
    second = store(tmp_path, "run-2")
    later = job(job_id="run-2/1/run/1", run_id="run-2")
    hit = cache.lookup(second, "ab" + "c" * 62, later)
    assert hit is not None and hit.cached and hit.metrics == {}
    assert hit.outputs["n"] == 1
    assert hit.outputs["file"] == {"$file": "steps/0001-step/files/out.txt", "root": "run"}
    assert (second.local_path("steps/0001-step/files") / "out.txt").read_text() == "data"
    assert cache.lookup(second, "ab" + "d" * 62, later) is None


def test_the_second_writer_keeps_the_first_and_failures_and_rows_are_not_saved(
    tmp_path: Path,
) -> None:
    run = store(tmp_path)
    cache.save(run, "k1" + "0" * 62, job(), Result(0, outputs={"n": 1}))
    cache.save(run, "k1" + "0" * 62, job(), Result(0, outputs={"n": 2}))
    hit = cache.lookup(run, "k1" + "0" * 62, job())
    assert hit is not None and hit.outputs == {"n": 1}
    cache.save(run, "k2" + "0" * 62, job(), Result(1, reason="failed"))
    cache.save(run, "k3" + "0" * 62, job(), Result(2, outputs={}))
    cache.save(run, "k4" + "0" * 62, job(), Result(0, outputs={"rows": {"$type": "Rows"}}))
    for name in ("k2", "k3", "k4"):
        assert cache.lookup(run, name + "0" * 62, job()) is None


def test_a_broken_entry_is_a_miss(tmp_path: Path) -> None:
    run = store(tmp_path)
    cache.save(run, "k5" + "0" * 62, job(), Result(0, outputs={}))
    entry = tmp_path / "runs/.cache/k5" / ("k5" + "0" * 62) / "result.json"
    entry.write_text("{")
    assert cache.lookup(run, "k5" + "0" * 62, job()) is None
    entry.write_text(json.dumps({"code": 0}))
    assert cache.lookup(run, "k5" + "0" * 62, job()) is None


def test_the_key_follows_the_values_of_the_non_secret_variables_never_a_secret(
    tmp_path: Path,
) -> None:
    step_job = job({"text": "a"}, env={"MODE": "MODE", "TOKEN": "TOKEN"}, secret_names=["TOKEN"])
    project, run = tmp_path / "project", store(tmp_path)

    def made(environ: dict[str, str]) -> str:
        return cache.cache_key(step_job, STEP, project, run, environ)

    base = made({"MODE": "fast", "TOKEN": "one"})
    assert made({"MODE": "fast", "TOKEN": "one"}) == base
    assert made({"MODE": "slow", "TOKEN": "one"}) != base
    assert made({"TOKEN": "one"}) != base  # unset is not the same as set
    assert made({"MODE": "fast", "TOKEN": "two"}) == base  # a secret's value is not in the key
    renamed = job({"text": "a"}, env={"MODE": "OTHER_MODE"}, secret_names=[])
    assert cache.cache_key(renamed, STEP, project, run, {"OTHER_MODE": "x"}) != cache.cache_key(
        renamed, STEP, project, run, {"OTHER_MODE": "y"}
    )


def test_the_worker_key_reads_the_environment_of_the_run(tmp_path: Path) -> None:
    from skein.worker.execute import cache_key_of

    step_job = job({"text": "a"}, env={"MODE": "MODE"})
    run, project = store(tmp_path), tmp_path / "project"
    one = cache_key_of(step_job, STEP, project, run, {"MODE": "a"})
    two = cache_key_of(step_job, STEP, project, run, {"MODE": "b"})
    assert one is not None and two is not None and one != two
