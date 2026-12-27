"""Convert portable job values and validate returned outputs."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from skein.language.keywords import parse_duration
from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import Result
from skein.rows import read
from skein.sdk.step import File
from skein.sdk.values import (
    SECRET_KEY,
    TYPE_KEY,
    VALUE_TYPES,
    Folder,
    Rows,
    Slice,
    is_secret,
    is_uri,
    is_value,
)
from skein.storage.paths import INPUTS, local_file
from skein.storage.store import RunStore


def _local_source(value: dict[str, Any], project: Path, store: RunStore) -> str:
    """The local path of a `Rows` or `Chunk` source; a URI stays as it is. The file is
    not checked here: only the files driver reads it, and it detects a change."""
    source = value.get("source")
    if not isinstance(source, str) or not source:
        raise ValueError("a large source must name its source")
    root = value.get("root")
    if root is None and is_uri(source):
        return source
    return str(local_file(value, project, store, "source"))


def _value(value: dict[str, Any], project: Path, store: RunStore) -> Any:
    """A `Rows`, `Slice` or `Chunk` from its JSON form in a job."""
    plain = {key: item for key, item in value.items() if key != "root"}
    if value[TYPE_KEY] == "Slice":
        rows = _value(value["rows"], project, store) if is_value(value.get("rows")) else None
        if not isinstance(rows, Rows):
            raise ValueError("a Slice must hold a Rows value")
        plain["rows"] = rows.to_json()
    else:
        plain["source"] = _local_source(value, project, store)
    if value[TYPE_KEY] == "Rows":
        index = value.get("index")
        if not (isinstance(index, dict) and index.get("root") in ("run", "abs", "store")):
            raise ValueError("the index of a Rows value must be a file in the run store")
        path = local_file(index, project, store)  # `abs`: of an earlier run (docs/09)
        if not path.is_file():
            raise ValueError("the index of a Rows value must be an existing file")
        plain["index"] = str(path)
    return VALUE_TYPES[value[TYPE_KEY]].from_json(plain)


def _row(part: Any, field: str | None) -> Any:
    """The one row of a `Slice`, or one field of it: read here, by the worker of the step,
    never by the engine (docs/20 · Loop variables)."""
    if not isinstance(part, Slice) or part.stop - part.start != 1:
        raise ValueError("a row is read from a pass of one row")
    row = read(part.rows, part.start, part.stop)[0]
    if field is None:
        return row
    if not isinstance(row, dict) or field not in row:
        raise ValueError(f"row {part.start} has no field {field!r}")
    return row[field]


def fill(value: dict[str, Any], convert: Callable[[Any], Any]) -> str:
    """The text of a `$template`, with each part as text: nothing for null, a file as its
    path."""

    def text(part: Any) -> str:
        part = convert(part)
        if part is None:
            return ""
        return str(part.path) if isinstance(part, File) else str(part)

    template: str = value["$template"]
    return template.format(**{name: text(part) for name, part in value["parts"].items()})


def parameters(
    job: StepJob,
    step: StepDef,
    project: Path,
    store: RunStore,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The arguments of the step. A secret setting is read from `environ`, and only when the
    engine named it for this job: the text of an output cannot ask for one."""
    allowed = job.options.get("secret_settings", [])

    def convert(value: Any) -> Any:
        if isinstance(value, dict) and "$row" in value:
            return _row(convert(value["$row"]), value.get("field"))
        if isinstance(value, dict) and "$template" in value:
            return fill(value, convert)
        if is_secret(value):
            variable = value[SECRET_KEY]
            if variable not in allowed:
                raise ValueError(f"{variable} is not a secret setting of this line")
            if environ is None or variable not in environ:
                raise ValueError(f"the secret setting {variable} is not set")
            return environ[variable]
        if is_value(value):
            return _value(value, project, store)
        if isinstance(value, dict) and value.get("root") == "uri":
            return File(str(value["$file"]))
        if isinstance(value, dict) and "$file" in value:
            path = local_file(value, project, store)
            if not path.is_file():
                raise ValueError(f"a file parameter must refer to an existing file: {path}")
            return File(path)
        if isinstance(value, dict) and "$folder" in value:
            return Folder.at(local_file(value, project, store, "$folder"))
        if isinstance(value, list):
            return [convert(item) for item in value]
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        return value

    result = {name: convert(value) for name, value in job.params.items()}
    for param in step.params:
        if param.type == "duration" and param.name in result:
            value = result[param.name]
            # A reference can give text, such as `often = "2 h"` in `[config]`.
            value = parse_duration(value) if isinstance(value, str) else timedelta(seconds=value)
            if value is None:
                raise ValueError(f"parameter {param.name}: not a duration; use ms, s, min, h or d")
            result[param.name] = value
    return result


def matches_type(value: Any, annotation: str) -> bool:
    """Whether a returned output value has its declared type."""
    if annotation.startswith("list[") and annotation.endswith("]"):
        return isinstance(value, list) and all(
            matches_type(item, annotation[5:-1]) for item in value
        )
    if annotation == "any":
        return True
    types = {
        "str": str,
        "int": int,
        "float": float,
        "bool": bool,
        "dict": dict,
        "list": list,
        "File": File,
        "Folder": Folder,
        "Rows": Rows,
    }
    expected = types.get(annotation)
    if expected is None:
        return False
    if annotation == "int":
        return type(value) is int
    if annotation == "float":
        return isinstance(value, float) and math.isfinite(value)
    return isinstance(value, expected)


def _portable_source(source: str, project: Path | None, run_root: Path) -> dict[str, Any]:
    """A source as the context keeps it: a path under the run or project root, the
    absolute path of a file outside both, or a URI."""
    if is_uri(source):
        return {"source": source}
    path = Path(source).resolve()
    staged = run_root.resolve().parent / INPUTS
    if path.is_relative_to(staged):
        digest, name = path.relative_to(staged).parts  # `inputs/<hash>/<name>`
        return {"source": f"{INPUTS}/{digest}", "root": "store", "name": name, "snapshot": True}
    if path.is_relative_to(run_root.resolve()):
        return {"source": str(path.relative_to(run_root.resolve())), "root": "run"}
    if project is not None and path.is_relative_to(project.resolve()):
        return {"source": str(path.relative_to(project.resolve())), "root": "project"}
    return {"source": str(path), "root": "abs"}


def outputs(
    result: Result, step: StepDef, job: StepJob, store: RunStore, project: Path | None = None
) -> dict[str, Any]:
    if set(result.outputs) != set(step.outputs):
        raise ValueError("output names differ from the step declaration")
    for name, annotation in step.outputs.items():
        if result.outputs[name] is None and name in step.output_rules:
            continue  # the rules said whether it may be empty
        if not matches_type(result.outputs[name], annotation):
            raise ValueError(f"output {name} must have type {annotation}")
    workdir = store.local_path(job.workdir)
    if workdir is None:
        raise ValueError("a step needs a work folder on this machine")

    def portable(value: Any) -> Any:
        if isinstance(value, Rows):
            root = store.local_path("")
            if root is None:
                raise ValueError("a step needs a run store with files on this machine")
            index = value.index.path.resolve()
            if not index.is_file() or not index.is_relative_to(root.resolve()):
                raise ValueError("the index of a Rows output must be a file in the run store")
            data = value.to_json()
            data.update(_portable_source(value.source, project, root))
            data["index"] = {"$file": str(index.relative_to(root.resolve())), "root": "run"}
            return data
        if isinstance(value, Folder):
            path = value.path.resolve()
            root = store.local_path("")
            if root is None or not path.is_dir() or not path.is_relative_to(workdir.resolve()):
                raise ValueError("Folder outputs must exist inside this execution's workdir")
            return {"$folder": str(path.relative_to(root.resolve())), "root": "run"}
        if isinstance(value, File) and value.is_remote:
            return {"$file": str(value.path), "root": "uri"}
        if isinstance(value, File):
            path = value.path.resolve()
            if not path.is_file() or not path.is_relative_to(workdir.resolve()):
                raise ValueError("File outputs must exist inside this execution's workdir")
            root = store.local_path("")
            if root is None:
                raise ValueError("a step needs a run store with files on this machine")
            return {"$file": str(path.relative_to(root)), "root": "run"}
        if isinstance(value, list):
            return [portable(item) for item in value]
        if isinstance(value, dict):
            return {key: portable(item) for key, item in value.items()}
        return value

    data = {name: portable(value) for name, value in result.outputs.items()}
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    if len(encoded) > job.options.get("max_output_bytes", 1048576):
        raise ValueError("outputs exceed max_output_bytes; return a File for large data")
    return data
