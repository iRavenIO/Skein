"""`run://<run>/<flow>/<name>`: what an earlier run returned, as an input of a new one
(docs/09 · Results of an earlier run)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.api.fetching import flow_of, refresh, run_states
from skein.api.naming import now_at
from skein.model.feature import FEATURE_SUFFIX
from skein.model.plan import Problem
from skein.registry.remote import UNREADABLE
from skein.storage.paths import local_file
from skein.storage.store import RunStore

if TYPE_CHECKING:
    from skein.api.planning import Planning

PREFIX = "run://"


@dataclass
class Earlier:
    """The inputs of a run with every `run://` value replaced by what it names."""

    inputs: dict[str, Any]
    resolved: dict[str, str] = field(default_factory=dict)  # input -> `run://` with the run id
    problems: list[Problem] = field(default_factory=list)


def resolve_inputs(sk: Planning, inputs: Mapping[str, Any]) -> Earlier:
    found = Earlier(dict(inputs))
    for name, value in inputs.items():
        if not isinstance(value, str) or not value.startswith(PREFIX):
            continue
        try:
            run_id, feature, returned = _parts(value)
            folder = _run_folder(sk, run_id, feature)
            found.inputs[name] = _returned(sk, folder, returned)
            found.resolved[name] = f"{PREFIX}{folder.name}/{feature}/{returned}"
        except ValueError as error:
            hint = "Write run://<last or run id>/<flow>/<name of a RETURN value>."
            found.inputs[name] = None  # known to be wrong: no further problem about it
            found.problems.append(Problem(UNREADABLE, f"input {name}: {error}", None, hint))
    return found


def _parts(text: str) -> tuple[str, str, str]:
    run_id, _, rest = text.removeprefix(PREFIX).partition("/")
    feature, _, name = rest.rpartition("/")
    if not (run_id and feature and name):
        raise ValueError(f"{text} does not name a run, a flow and a value")
    return run_id, feature, name


def _run_folder(sk: Planning, run_id: str, feature: str) -> Path:
    if run_id == "last":
        path = _feature_file(sk, feature)
        # By the time in run.json: ids of runs started within one second have no order.
        runs = sorted(sk.runs_of(path, "passed"), key=lambda run: str(run["started"]))
        for found in reversed(runs):
            folder = refresh(sk, str(found["id"]))
            if not _data(folder).get("dry_run"):
                return folder
        raise ValueError(f"no passed run of {_shown(sk, path)} in {sk.runs_dir()}")
    folder = sk.runs_dir() / run_id if "/" in run_id else refresh(sk, run_id)
    if "/" in run_id or not (folder / "run.json").is_file():
        raise ValueError(f"no run {run_id!r} in {sk.runs_dir()}")
    data = _data(folder)
    ran = now_at(flow_of(sk, {"feature": None, **data}))
    if not _matches(sk, ran, feature):
        raise ValueError(f"run {run_id} is a run of {_shown(sk, ran)}, not of {feature}")
    if data.get("status") != "passed":
        raise ValueError(f"run {run_id} has not passed; its status is {data.get('status')}")
    return folder


def _data(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / "run.json").read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f"the run in {folder} cannot be read: {error}") from None
    return data if isinstance(data, dict) else {}


def _feature_file(sk: Planning, text: str) -> Path:
    """The flow that a stem or a path names: of the flows folder, or one that has a
    run. A path wins over a stem only when it has its suffix or a folder."""
    files = {file.resolve() for file in sk.flows()}
    files |= {now_at(flow_of(sk, data)).resolve() for _, data in run_states(sk)}
    found = sorted(file for file in files if _matches(sk, file, text))
    there = [file for file in found if file.is_file()] or found
    if not there:
        raise ValueError(f"no flow {text!r} in {sk.config.flows} and no run of one")
    if len(there) > 1:
        names = ", ".join(_shown(sk, file) for file in there)
        raise ValueError(f"{text!r} names more than one flow; write its path: {names}")
    return there[0]


def _matches(sk: Planning, file: Path, text: str) -> bool:
    if "/" not in text and not text.endswith(FEATURE_SUFFIX):
        return file.stem == text
    shown = _shown(sk, file)
    return text in (shown, shown.removesuffix(file.suffix))


def _shown(sk: Planning, file: Path) -> str:
    """The path relative to the flows folder, else to the project."""
    root = Path(sk.root).resolve()
    for folder in ((root / sk.config.flows).resolve(), root):
        if file.resolve().is_relative_to(folder):
            return file.resolve().relative_to(folder).as_posix()
    return str(file)


def _returned(sk: Planning, folder: Path, name: str) -> Any:
    returned = _data(folder).get("returned") or {}
    if list(returned) == ["value"]:  # one value without a name: `result`, as in `export`
        returned = {"result": returned["value"]}
    if name not in returned:
        names = ", ".join(returned) or "nothing"
        raise ValueError(f"run {folder.name} returned no {name!r}; it returned {names}")
    store = sk.open_run(folder.name)
    return _portable(returned[name], Path(sk.root), store)


def _portable(value: Any, project: Path, store: RunStore) -> Any:
    """The value with files and folders as absolute paths, so another run can read it. A
    `Rows` value keeps its form; its files are named by absolute paths too."""
    if isinstance(value, list):
        return [_portable(item, project, store) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("root") == "uri":
        return value["$file"]
    for key in ("$file", "$folder"):
        if key in value:
            return str(local_file(value, project, store, key))
    found = {name: _portable(item, project, store) for name, item in value.items()}
    if "source" in value and value.get("root") in ("run", "project"):
        found["source"] = str(local_file(value, project, store, "source"))
        found["root"] = "abs"
    if isinstance(value.get("index"), dict) and isinstance(found["index"], str):
        found["index"] = {"$file": found["index"], "root": "abs"}
    return found
