"""Convert portable job values and validate returned outputs."""

from __future__ import annotations

import json
import math
from datetime import timedelta
from pathlib import Path
from typing import Any

from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import Result
from skein.rows import read
from skein.sdk.step import File
from skein.sdk.values import TYPE_KEY, VALUE_TYPES, Rows, Slice, is_uri, is_value
from skein.storage.store import DirectoryStore, RunStore


def _local_source(value: dict[str, Any], project: Path, store: RunStore) -> str:
    """The local path of a `Rows` or `Chunk` source; a URI stays as it is. The file is
    not checked here: only the files driver reads it, and it detects a change."""
    source = value.get("source")
    if not isinstance(source, str) or not source:
        raise ValueError("a large source must name its source")
    root = value.get("root")
    if root is None and is_uri(source):
        return source
    path: Path | None
    if root == "project":
        path = DirectoryStore(project).local_path(source)
    elif root == "run":
        path = store.local_path(source)
    else:
        raise ValueError("a large source path must name its project or run root")
    if path is None:
        raise ValueError("a large source path must stay inside its root")
    return str(path)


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
        if not (isinstance(index, dict) and index.get("root") == "run"):
            raise ValueError("the index of a Rows value must be a file in the run store")
        path = store.local_path(index.get("$file", ""))
        if path is None or not path.is_file():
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


def parameters(job: StepJob, step: StepDef, project: Path, store: RunStore) -> dict[str, Any]:
    def convert(value: Any) -> Any:
        if isinstance(value, dict) and "$row" in value:
            return _row(convert(value["$row"]), value.get("field"))
        if is_value(value):
            return _value(value, project, store)
        if isinstance(value, dict) and "$file" in value:
            path: Path | None
            if value.get("root") == "project":
                path = DirectoryStore(project).local_path(value["$file"])
            elif value.get("root") == "run":
                path = store.local_path(value["$file"])
            else:
                raise ValueError("a file parameter must name its project or run root")
            if path is None or not path.is_file():
                raise ValueError("a file parameter must refer to an existing local file")
            return File(path)
        if isinstance(value, list):
            return [convert(item) for item in value]
        if isinstance(value, dict):
            return {key: convert(item) for key, item in value.items()}
        return value

    result = {name: convert(value) for name, value in job.params.items()}
    for param in step.params:
        if param.type == "duration" and param.name in result:
            result[param.name] = timedelta(seconds=result[param.name])
    return result


def matches_type(value: Any, annotation: str) -> bool:
    """Whether a returned output value has its declared type."""
    if annotation.startswith("list[") and annotation.endswith("]"):
        return isinstance(value, list) and all(
            matches_type(item, annotation[5:-1]) for item in value
        )
    types = {
        "str": str,
        "int": int,
        "float": float,
        "bool": bool,
        "dict": dict,
        "list": list,
        "File": File,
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
    """A source as the context keeps it: a path under the run or project root, or a URI."""
    if is_uri(source):
        return {"source": source}
    path = Path(source).resolve()
    if path.is_relative_to(run_root.resolve()):
        return {"source": str(path.relative_to(run_root.resolve())), "root": "run"}
    if project is not None and path.is_relative_to(project.resolve()):
        return {"source": str(path.relative_to(project.resolve())), "root": "project"}
    raise ValueError("the source of a Rows value must be in the project, the run store or a URI")


def outputs(
    result: Result, step: StepDef, job: StepJob, store: RunStore, project: Path | None = None
) -> dict[str, Any]:
    if set(result.outputs) != set(step.outputs):
        raise ValueError("output names differ from the step declaration")
    for name, annotation in step.outputs.items():
        if not matches_type(result.outputs[name], annotation):
            raise ValueError(f"output {name} must have type {annotation}")
    workdir = store.local_path(job.workdir)
    if workdir is None:
        raise ValueError("V1 requires a local work directory")

    def portable(value: Any) -> Any:
        if isinstance(value, Rows):
            root = store.local_path("")
            if root is None:
                raise ValueError("V1 requires a local run store")
            index = value.index.path.resolve()
            if not index.is_file() or not index.is_relative_to(root.resolve()):
                raise ValueError("the index of a Rows output must be a file in the run store")
            data = value.to_json()
            data.update(_portable_source(value.source, project, root))
            data["index"] = {"$file": str(index.relative_to(root.resolve())), "root": "run"}
            return data
        if isinstance(value, File):
            path = value.path.resolve()
            if not path.is_file() or not path.is_relative_to(workdir.resolve()):
                raise ValueError("File outputs must exist inside this execution's workdir")
            root = store.local_path("")
            if root is None:
                raise ValueError("V1 requires a local run store")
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
