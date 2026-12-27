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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.rows import read
from skein.sdk.step import File
from skein.sdk.values import TYPE_KEY, Slice
from skein.storage.fingerprints import NAME, Fingerprints, content_hash
from skein.storage.paths import local_file
from skein.storage.store import RunStore
from skein.worker.values import fill

FOLDER = ".cache"
# The keys of a file-like value that tell its content, not where it is.
CONTENT = ("sha256", "stamp", "fingerprint", "size", "mtime_ns", "count", "header", "snapshot")


def cache_root(store: RunStore) -> Path | None:
    """`<runs>/.cache`: beside the runs, so that every run of a project shares it."""
    run = store.local_path("")
    return None if run is None else run.parent / FOLDER


def _known(store: RunStore) -> Fingerprints:
    root = cache_root(store)
    return Fingerprints((root or Path(FOLDER)) / NAME)


def _rows_summary(rows: dict[str, Any]) -> dict[str, Any]:
    return {k: rows.get(k) for k in ("sha256", "count", "format", "header")}


def _normal(value: Any, project: Path, store: RunStore) -> Any:
    """The value with every file-like part replaced by a hash of its content."""
    if isinstance(value, list):
        return [_normal(item, project, store) for item in value]
    if not isinstance(value, dict):
        return value
    if "$template" in value:
        # The key holds the filled text, so equal texts of two rows are one question.
        return fill(value, lambda part: _filled(part, project, store))
    if "$row" in value:
        part = Slice.from_json(_portable_slice(value["$row"], project, store))
        row = read(part.rows, part.start, part.start + 1)[0]
        field = value.get("field")
        return {"$row": row if field is None else row.get(field) if isinstance(row, dict) else row}
    if value.get("root") == "uri":  # the object is not read; its plugin gave the fingerprint
        return {"$file": value["$file"], "fingerprint": value.get("fingerprint")}
    if "$file" in value:
        return {"$file": content_hash(value, local_file(value, project, store), _known(store))}
    if "$folder" in value:
        path = local_file(value, project, store, "$folder")
        return {"$folder": content_hash(value, path, _known(store))}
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
        path = local_file(value, project, store, "source")
        with path.open("rb") as stream:
            stream.seek(int(value["start"]))
            data = stream.read(int(value["stop"]) - int(value["start"]))
        return {"$chunk": hashlib.sha256(data).hexdigest()}
    return {key: _normal(item, project, store) for key, item in value.items()}


def content_of(value: Any, project: Path, store: RunStore) -> Any:
    """The value with each file as the hash of its content, and each part of a row as read."""
    return _normal(value, project, store)


def _filled(part: Any, project: Path, store: RunStore) -> Any:
    """A part of a template as the worker gives it to the step."""
    if isinstance(part, dict) and "$row" in part:
        return _normal(part, project, store)["$row"]
    if isinstance(part, dict) and part.get("root") == "uri":
        return File(str(part["$file"]))
    if isinstance(part, dict) and "$file" in part:
        return File(local_file(part, project, store))
    return part


def _portable_slice(value: dict[str, Any], project: Path, store: RunStore) -> dict[str, Any]:
    """A `Slice` of a job with the local paths of its `Rows`, as the worker reads it."""
    rows = dict(value["rows"])
    rows["source"] = str(local_file(rows, project, store, "source"))
    rows["index"] = str(local_file(rows["index"], project, store))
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


@dataclass(frozen=True)
class Key:
    """The key of a job, with what a later miss needs to say why it missed."""

    key: str
    place: str  # the same for every job of one step with the same parameters by name
    parts: dict[str, str]  # step, code, params, drivers, env -> the hash of that part
    detail: dict[str, dict[str, Any]]  # the hash of every item of code, params and drivers


def _digest(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _by_name(value: Any) -> Any:
    """The parameters without what tells the content of a file: two jobs with an equal
    result read the same places."""
    if isinstance(value, list):
        return [_by_name(item) for item in value]
    if not isinstance(value, dict):
        return value
    file_like = TYPE_KEY in value or "$file" in value or "$folder" in value
    return {k: _by_name(v) for k, v in value.items() if not (file_like and k in CONTENT)}


def make_key(
    job: StepJob,
    step: StepDef,
    project: Path,
    store: RunStore,
    environ: Mapping[str, str] | None = None,
    code: dict[str, Any] | None = None,
) -> Key:
    """The key is the SHA-256 of the canonical JSON of the step hash, the identity of its
    code, the parameters (files by content), for each driver its binding name, `use` and
    non-secret settings, and the values of the non-secret variables the step reads."""
    drivers = {}
    for name, binding in sorted(job.drivers.items()):
        # Of a service: what it is, and not the address that it has in this run.
        source = binding.get("served", binding)
        drivers[name] = {
            "binding": binding.get("binding", name),
            "use": source.get("use"),
            # What a tracer gets of a call does not change its answer.
            "settings": {k: v for k, v in source.get("settings", {}).items() if k != "capture"},
        }
    params = _normal(job.params, project, store)
    material = {
        "step": job.step_hash,
        "code": code or {},
        "params": params,
        "drivers": drivers,
        "env": _env_values(job, environ),
    }
    return Key(
        key=_digest(material),
        place=_digest([job.step, _by_name(job.params)]),
        parts={name: _digest(value) for name, value in material.items()},
        detail={
            "code": code or {},
            "params": {name: _digest(value) for name, value in params.items()},
            "drivers": {str(item["binding"]): _digest(item) for item in drivers.values()},
        },
    )


def cache_key(
    job: StepJob,
    step: StepDef,
    project: Path,
    store: RunStore,
    environ: Mapping[str, str] | None = None,
    code: dict[str, Any] | None = None,
) -> str:
    return make_key(job, step, project, store, environ, code).key


def miss(store: RunStore, made: Key, job: StepJob) -> str | None:
    """Why a job with the same step and parameters had a result before and this one has
    none: the first part of the key that differs. None when there was no such job."""
    root = cache_root(store)
    if root is None:
        return None
    try:
        before = json.loads(_last(root, made.place).read_text(encoding="utf-8"))
        parts, detail = before["parts"], before["detail"]
        changed = next((n for n in made.parts if parts.get(n) != made.parts[n]), None)
        if changed is None:
            return None  # the entry itself is gone or broken
        if changed in ("step", "code"):
            what = _changed_code(detail["code"], made.detail["code"])
            return f"code changed ({what})" if what else "code changed"
        if changed == "env":
            return "environment changed"
        old, new = detail[changed], made.detail[changed]
        name = next((n for n in (*new, *old) if old.get(n) != new.get(n)), "")
        if changed == "drivers":
            return f"settings changed ({name})"
        return f"input changed ({_shown(job.params.get(name), name)})"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _changed_code(old: dict[str, Any], new: dict[str, Any]) -> str:
    """The first file that differs, or the package whose version does."""
    before, after = old.get("files", {}), new.get("files", {})
    for name in (*after, *before):
        if before.get(name) != after.get(name):
            return str(name)
    return str(new.get("dist") or ("skein" if "skein" in new else ""))


def _shown(value: Any, name: str) -> str:
    """An input as its path, when it is a file or folder the user named."""
    if isinstance(value, dict) and value.get("root") in ("project", "abs"):
        if "$folder" in value:
            return str(value["$folder"]).rstrip("/") + "/"
        return str(value.get("$file") or value.get("source") or name)
    return name


def _last(root: Path, place: str) -> Path:
    return root / "last" / place[:2] / f"{place}.json"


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


def save(store: RunStore, key: str, job: StepJob, result: Result, made: Key | None = None) -> None:
    """Store a successful result, atomically: a temporary folder, then a rename. When two
    jobs write one key at once the second rename finds the folder there and keeps the first."""
    root = cache_root(store)
    if root is None or result.code != 0 or result.skipped or result.pending or result.is_fallback:
        return
    target = _folder(root, key)
    if target.exists():
        return
    temporary = root / f"tmp-{uuid.uuid4().hex}"
    try:
        (temporary / "files").mkdir(parents=True)
        taken: set[str] = set()
        outputs = _store_files(result.outputs, store, temporary / "files", taken)
        data = {**to_json(result), "outputs": outputs, "cached": False, "cache_miss": None}
        (temporary / "result.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        if made is not None:
            parts = json.dumps({"parts": made.parts, "detail": made.detail}, ensure_ascii=False)
            (temporary / "key.json").write_text(parts, "utf-8")
            last = _last(root, made.place)
            last.parent.mkdir(parents=True, exist_ok=True)
            os.replace(shutil.copyfile(temporary / "key.json", temporary / "last.json"), last)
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
    if "$folder" in value:
        raise ValueError("a Folder output is not cached")
    return {key: _store_files(item, store, files, taken) for key, item in value.items()}
