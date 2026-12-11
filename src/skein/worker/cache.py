"""The result cache of safe steps (docs/20 · The result cache).

A step that asks for it (`cache=True`) and runs on a safe line has its result stored under a
key made of the step, its parameters (files by the hash of their content) and the
non-secret settings of its drivers. The worker looks the key up before it runs the step and
saves it after a successful attempt. The engine only says whether caching is on
(`job.options["cache"]`); it never reads data.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.rows import read
from skein.sdk.values import TYPE_KEY, Slice
from skein.storage.store import DirectoryStore, RunStore

FOLDER = ".cache"


def cache_root(store: RunStore) -> Path | None:
    """`<runs>/.cache`: beside the runs, so that every run of a project shares it."""
    run = store.local_path("")
    return None if run is None else run.parent / FOLDER


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _local(value: dict[str, Any], key: str, project: Path, store: RunStore) -> Path:
    root, name = value.get("root"), value[key]
    path = (
        DirectoryStore(project).local_path(name)
        if root == "project"
        else store.local_path(name)
        if root == "run"
        else None
    )
    if path is None:
        raise ValueError(f"{name} is not a local file")
    return path


def _rows_summary(rows: dict[str, Any]) -> dict[str, Any]:
    return {k: rows.get(k) for k in ("sha256", "count", "format", "header")}


def _normal(value: Any, project: Path, store: RunStore) -> Any:
    """The value with every file-like part replaced by a hash of its content."""
    if isinstance(value, list):
        return [_normal(item, project, store) for item in value]
    if not isinstance(value, dict):
        return value
    if "$row" in value:
        part = Slice.from_json(_portable_slice(value["$row"], project, store))
        row = read(part.rows, part.start, part.start + 1)[0]
        field = value.get("field")
        return {"$row": row if field is None else row.get(field) if isinstance(row, dict) else row}
    if "$file" in value:
        return {"$file": _file_hash(_local(value, "$file", project, store))}
    kind = value.get(TYPE_KEY)
    if kind == "Rows":
        return {"$rows": _rows_summary(value)}
    if kind == "Slice":
        return {
            "$slice": _rows_summary(value["rows"]),
            "start": value["start"],
            "stop": value["stop"],
        }
    if kind == "Chunk":
        path = _local(value, "source", project, store)
        with path.open("rb") as stream:
            stream.seek(int(value["start"]))
            data = stream.read(int(value["stop"]) - int(value["start"]))
        return {"$chunk": hashlib.sha256(data).hexdigest()}
    return {key: _normal(item, project, store) for key, item in value.items()}


def _portable_slice(value: dict[str, Any], project: Path, store: RunStore) -> dict[str, Any]:
    """A `Slice` of a job with the local paths of its `Rows`, as the worker reads it."""
    rows = dict(value["rows"])
    rows["source"] = str(_local(rows, "source", project, store))
    rows["index"] = str(_local(rows["index"], "$file", project, store))
    rows.pop("root", None)
    return {**value, "rows": rows}


def _env_values(job: StepJob, environ: Mapping[str, str] | None) -> dict[str, str | None]:
    """The values of the non-secret variables the job reads (None when unset). The value of
    a secret never enters the key, nor does the value of a secret setting of a driver."""
    source = os.environ if environ is None else environ
    secret = set(job.secret_names)
    hidden = {
        variable
        for binding in job.drivers.values()
        for variable in binding.get("secret_settings", {}).values()
    }
    return {
        name: source.get(mapped)
        for name, mapped in sorted(job.env.items())
        if name not in secret and name not in hidden and mapped not in hidden
    }


def cache_key(
    job: StepJob,
    step: StepDef,
    project: Path,
    store: RunStore,
    environ: Mapping[str, str] | None = None,
) -> str:
    """The SHA-256 of the canonical JSON of the step hash, the parameters (files by content),
    for each driver its binding name, `use` and non-secret settings, and the values of the
    non-secret environment variables the step reads."""
    drivers = {
        name: {
            "binding": binding.get("binding", name),
            "use": binding.get("use"),
            "settings": binding.get("settings", {}),
        }
        for name, binding in sorted(job.drivers.items())
    }
    material = {
        "step": job.step_hash,
        "params": _normal(job.params, project, store),
        "drivers": drivers,
        "env": _env_values(job, environ),
    }
    text = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _folder(root: Path, key: str) -> Path:
    return root / key[:2] / key


def lookup(store: RunStore, key: str, job: StepJob) -> Result | None:
    """The stored result, with its files copied into the job's workdir; None on a miss or
    when the entry is broken (a broken cache folder is a miss, never a failure)."""
    root = cache_root(store)
    if root is None:
        return None
    folder = _folder(root, key)
    try:
        data = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        workdir = store.local_path(job.workdir)
        if workdir is None:
            return None
        workdir.mkdir(parents=True, exist_ok=True)
        outputs = _restore(data["outputs"], folder, workdir, job.workdir)
        result: Result = from_json(Result, {**data, "outputs": outputs})
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return Result(result.code, outputs=result.outputs, message=result.message, cached=True)


def _restore(value: Any, folder: Path, workdir: Path, relative: str) -> Any:
    if isinstance(value, list):
        return [_restore(item, folder, workdir, relative) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("root") == "cache" and "$file" in value:
        name = value["$file"]
        source = folder / "files" / name
        shutil.copyfile(source, workdir / name)
        return {"$file": f"{relative}/{name}", "root": "run"}
    return {key: _restore(item, folder, workdir, relative) for key, item in value.items()}


def save(store: RunStore, key: str, job: StepJob, result: Result) -> None:
    """Store a successful result, atomically: a temporary folder, then a rename. When two
    jobs write one key at once the second rename finds the folder there and keeps the first."""
    root = cache_root(store)
    if root is None or result.code != 0 or result.skipped or result.pending:
        return
    target = _folder(root, key)
    if target.exists():
        return
    temporary = root / f"tmp-{uuid.uuid4().hex}"
    try:
        (temporary / "files").mkdir(parents=True)
        taken: set[str] = set()
        outputs = _store_files(result.outputs, store, temporary / "files", taken)
        data = {**to_json(result), "outputs": outputs, "cached": False}
        (temporary / "result.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):  # another job saved this key first: keep it
            os.rename(temporary, target)
    except (OSError, ValueError):
        pass  # a cache that cannot be written is no failure
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def _store_files(value: Any, store: RunStore, files: Path, taken: set[str]) -> Any:
    if isinstance(value, list):
        return [_store_files(item, store, files, taken) for item in value]
    if not isinstance(value, dict):
        return value
    if "$file" in value and value.get("root") == "run":
        source = store.local_path(value["$file"])
        if source is None or not source.is_file():
            raise ValueError("an output file is gone")
        name = Path(value["$file"]).name
        while name in taken:
            name = f"{len(taken)}-{name}"
        taken.add(name)
        shutil.copyfile(source, files / name)
        return {"$file": name, "root": "cache"}
    if value.get(TYPE_KEY) == "Rows":
        raise ValueError("a Rows output is not cached")
    return {key: _store_files(item, store, files, taken) for key, item in value.items()}
