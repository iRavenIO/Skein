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
from skein.sdk.step import File
from skein.storage.store import DirectoryStore, RunStore


def parameters(job: StepJob, step: StepDef, project: Path, store: RunStore) -> dict[str, Any]:
    def convert(value: Any) -> Any:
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
    }
    expected = types.get(annotation)
    if expected is None:
        return False
    if annotation == "int":
        return type(value) is int
    if annotation == "float":
        return isinstance(value, float) and math.isfinite(value)
    return isinstance(value, expected)


def outputs(result: Result, step: StepDef, job: StepJob, store: RunStore) -> dict[str, Any]:
    if set(result.outputs) != set(step.outputs):
        raise ValueError("output names differ from the step declaration")
    for name, annotation in step.outputs.items():
        if not matches_type(result.outputs[name], annotation):
            raise ValueError(f"output {name} must have type {annotation}")
    workdir = store.local_path(job.workdir)
    if workdir is None:
        raise ValueError("V1 requires a local work directory")

    def portable(value: Any) -> Any:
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
