"""Interface 1 is frozen (docs/18 · What interface 1 holds). `interface_1.txt` is its snapshot.

A line is a name and its parts. A later version may add a line, or a part to a line; it never
removes or changes one, and an argument that it adds is optional. So a change of the snapshot is
right only when it adds. `python -m tests.unit.test_interface_1` prints the interface of today.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import inspect
import io
import json
import re
import shutil
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

import skein
import skein.look
import skein.sdk
import skein.testing
from skein.api.parts import Part, Parts
from skein.api.triggers import TriggerFiles
from skein.cli import main
from skein.model.job import StepJob
from skein.model.plan import Problem
from skein.model.protocols import Executor, FrameView, Handle, Kind, PlanView, Runtime
from skein.model.result import REASONS, Result
from skein.model.spans import Span
from skein.model.stores import RemoteRoot, RemoteStore
from skein.sdk.command import Command
from skein.sdk.driver import DriverStore
from skein.sdk.services import Service
from skein.sdk.sources import Source
from skein.sdk.step import Step
from skein.sdk.tracers import SpansLost, Tracer
from skein.sdk.triggers import ProjectInfo, StartLine, Trigger
from skein.storage import paths, services
from skein.storage.engine_lock import EngineLock
from skein.storage.layout import RunLayout
from skein.storage.once_remote import RemoteOnce
from skein.storage.segments import Segments
from skein.testing.stores import MemoryRoot
from skein.worker import cache, calls, capture, slots
from skein.worker.context import Metrics, StepContext

ROOT = Path(__file__).parents[2]
SNAPSHOT = Path(__file__).with_name("interface_1.txt")
SOURCE = ROOT / "src/skein"
GROUPS = (
    "steps", "drivers", "kinds", "executors", "commands", "sources", "stores", "tracers",
    "triggers",
)  # fmt: skip
PROTOCOLS = (
    Kind, Runtime, FrameView, PlanView, Executor, Handle, RemoteStore, RemoteRoot, Source, Command,
    Service, Trigger, Tracer,
)  # fmt: skip
CLASSES = (
    skein.Driver, DriverStore, skein.Settings, skein.StepLog, skein.File, skein.Folder, skein.Rows,
    skein.Slice, skein.Chunk, skein.Retry, Result, skein.ModelRefusal, skein.sdk.DriverError,
    Metrics, TriggerFiles, Parts, Part,
)  # fmt: skip
JSON_OF = {"job.json": StepJob, "result.json": Result, "span": Span}
DATA = (StartLine, ProjectInfo)
FUNCTIONS = (skein.capability, skein.setting)
DECORATORS = ("start", "given", "when", "then", "wait", "watch", "otherwise")
# Objects whose keys are names of the project and not of the interface.
OPEN = {"metrics", "outputs", "returns", "errors", "driver_errors", "inputs"}
# What the core uses of these classes itself. No document names it, so it is not in the interface.
OWN = {
    "allowed_methods", "calls", "fn", "from_json", "hide_secret", "hide_with", "job_excerpt",
    "kind_name", "line_trace", "record_call", "recorder", "required_method", "scripted", "slot",
    "to_json", "to_policy",
}  # fmt: skip
Interface = dict[str, list[str]]


def _word(text: object) -> str:
    return re.sub(r"\s+", "", str(text)).replace('"', "'")


def _default(value: object) -> str:
    items = value if isinstance(value, tuple) else (value,)
    plain = all(item is None or isinstance(item, bool | int | float | str) for item in items)
    return f"={_word(repr(value))}" if plain else "=..."


def _arguments(call: Any) -> list[str]:
    found, starred = [], False
    for name, one in inspect.signature(call).parameters.items():
        if name == "self":
            continue
        if one.kind is one.KEYWORD_ONLY and not starred:
            found.append("*")
            starred = True
        prefix = {"VAR_POSITIONAL": "*", "VAR_KEYWORD": "**"}.get(one.kind.name, "")
        starred = starred or prefix == "*"
        found.append(prefix + name + ("" if one.default is one.empty else _default(one.default)))
    return found


def _fields(cls: type) -> list[str]:
    found = []
    for item in dataclasses.fields(cls):
        missing = dataclasses.MISSING
        optional = item.default is not missing or item.default_factory is not missing
        default = "=..." if item.default is missing else _default(item.default)
        found.append(f"{item.name}:{_word(item.type)}{default if optional else ''}")
    return found


def _members(cls: type) -> Iterator[tuple[str, list[str]]]:
    """The attributes of a class, then each of its methods with its arguments."""
    own = [base for base in cls.__mro__ if base.__module__.startswith("skein")]
    attributes: dict[str, None] = {}
    methods: dict[str, Any] = {}
    for base in own:
        for name in getattr(base, "__annotations__", {}):
            attributes.setdefault(name)
        for name, value in vars(base).items():
            if name.startswith("_") or name in OWN:
                continue
            if isinstance(value, property):
                attributes.setdefault(name)
            elif isinstance(value, classmethod | staticmethod) or inspect.isfunction(value):
                methods.setdefault(name, getattr(cls, name))
    public = (name for name in attributes if not name.startswith("_") and name not in OWN)
    yield cls.__name__, sorted(public)
    for name in sorted(methods):
        yield f"{cls.__name__}.{name}", _arguments(methods[name])


def _layout() -> dict[str, list[str]]:
    run = RunLayout("RUN")
    one, line = run.attempt_dir(1, "KEY", 1), run.step_dir(1, "KEY")
    hooks = [run.hook_dir(1, "KEY", phase) for phase in ("on_failure", "cleanup")]
    remote = MemoryRoot("layout")
    records = RemoteOnce(remote)
    return {
        "store": [
            f"{paths.INPUTS}/<sha256>",
            records._key("<hash>"),
            records._files("<hash>"),
            f"{cache.FOLDER}/",
            f"{slots.SLOTS}/<binding>/<k>.lock",
            Segments(remote, "<run>").key(1),
            EngineLock(remote, "<run>").key,
        ],
        "run": [
            run.run_json,
            run.plan_json,
            run.journal,
            run.lock,
            run.core_log,
            run.context_snapshot("FRAME"),
            f"{line}/",
            f"{run.files_dir(1, 'KEY')}/",
            f"{one}/",
            *(f"{hook}/" for hook in hooks),
            f"{run.driver_state('BINDING')}",
            services.state_path("SERVICE"),
        ],
        "job": [
            Path(name).name
            for name in (run.job_json(one), run.result_json(one), run.step_log(one), "step.jsonl")
        ]
        + [calls.FILE, f"{capture.FOLDER}/<span>.json"],
    }


def _codes() -> list[str]:
    """Every problem code that the source names."""
    found = set()
    for path in SOURCE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            text = node.value if isinstance(node, ast.Constant) else None
            if isinstance(text, str) and re.fullmatch(r"[A-Z]\d{3}", text):
                found.add(text)
    return sorted(found)


def _groups() -> list[str]:
    """The entry point groups that the source names."""
    text = "\n".join(path.read_text(encoding="utf-8") for path in SOURCE.rglob("*.py"))
    return [f"skein.{name}" for name in GROUPS if f'"skein.{name}"' in text]


def code() -> Interface:
    """What a package builds on, read from the code."""
    found: Interface = {"interface": [str(skein.INTERFACE)], "groups": _groups()}
    for module in (skein, skein.look, skein.sdk, skein.testing):
        found[f"names {module.__name__}"] = sorted(module.__all__)
    for cls in PROTOCOLS + CLASSES:
        found.update(_members(cls))
    for data in DATA:
        found[data.__name__] = _fields(data)
    made_by_packages = (skein.sdk.DriverError, skein.File, skein.Retry, skein.ModelRefusal)
    for call in FUNCTIONS + made_by_packages + (SpansLost,):
        found[f"{call.__name__}()"] = _arguments(call)
    for name in skein.testing.__all__:
        if inspect.isfunction(getattr(skein.testing, name)):
            found[f"testing.{name}()"] = _arguments(getattr(skein.testing, name))
    for name in skein.look.__all__:
        value = getattr(skein.look, name)
        if inspect.isclass(value):
            found.update({f"look.{part}": given for part, given in _members(value)})
        elif inspect.isfunction(value):
            found[f"look.{name}()"] = _arguments(value)
    for name in DECORATORS:
        found[f"{name}()"] = _arguments(getattr(skein, name))
    # A decorator takes the attributes of a step class as its other arguments.
    found["step fields"] = sorted(n for n in Step.__annotations__ if n not in OWN)
    made = inspect.getsource(StepContext.__init__)
    found["ctx"] = sorted(set(re.findall(r"self\.([a-z]\w*)", made)))
    found.update({name: _fields(shown) for name, shown in JSON_OF.items()})
    found["call record"] = [f.name for f in dataclasses.fields(calls.CallRecord)]
    found["problem"] = [f.name for f in dataclasses.fields(Problem)]
    found["reasons"] = sorted(REASONS)
    found.update({f"files of a {name}": parts for name, parts in _layout().items()})
    found["problem codes"] = _codes()
    return found


def shape(value: Any, at: str = "", open_: bool = False) -> set[str]:
    """The names in a JSON value: `a.b`, and `a[].b` for an object in a list."""
    if isinstance(value, Mapping):
        if open_:
            return {f"{at}.*"}
        found = {f"{at}.{key}".lstrip(".") for key in value}
        for key, item in value.items():
            found |= shape(item, f"{at}.{key}".lstrip("."), key in OPEN)
        return found
    if isinstance(value, list) and not open_:
        return set().union(*(shape(item, f"{at}[]") for item in value))
    return set()


def _printed(*args: str) -> set[str]:
    """The names in the JSON that a command prints."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        main([*args, "--json"])
    return shape(json.loads(out.getvalue()))


def commands(root: Path) -> Interface:
    """The JSON of the commands, from a run of the help desk example and a flow with a fault."""
    shutil.copytree(
        ROOT / "examples/tickets", root, ignore=shutil.ignore_patterns(".runs", "__pycache__")
    )
    good, bad = "flows/answer-tickets.skein", "flows/bad.skein"
    (root / bad).write_text("FLOW: F\n  SCENARIO: Main\n    THEN nothing knows this\n")
    given = ["--input", "help=data/help.md", "--input", "tickets=data/tickets.csv"]
    with contextlib.chdir(root):
        found = {
            "check --json": _printed("check", good) | _printed("check", bad),
            "plan --json": _printed("plan", good, *given) | _printed("plan", bad),
            "run --json": _printed("run", good, *given) | _printed("run", bad),
            "show --json": _printed("show", "last"),
            "runs summary --json": _printed("runs", "summary", "last"),
        }
    return {name: sorted(parts) for name, parts in found.items()}


def snapshot() -> Interface:
    found: Interface = {}
    for line in SNAPSHOT.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, _, parts = line.partition(": ")
            found[name.rstrip(":")] = parts.split()
    return found


def compare(now: Interface, then: Interface) -> None:
    """Fails with what is gone, and apart from it with what is new."""
    gone = [f"{n}: {p}" for n, parts in then.items() for p in parts if p not in now.get(n, [])]
    gone += [f"{n}: the order" for n in then if _order(now, then, n)]
    gone += [name for name in then if name not in now]
    assert not gone, f"interface 1 is frozen; this was removed or changed: {gone}"
    new = [f"{n}: {p}" for n, parts in now.items() for p in parts if p not in then.get(n, [])]
    new += [name for name in now if name not in then]
    needed = [part for part in new if _is_needed(part)]
    assert not needed, f"a package of today does not give this argument: {needed}"
    assert not new, f"new in the interface; add it to {SNAPSHOT.name} and docs/18: {new}"


def _order(now: Interface, then: Interface, name: str) -> bool:
    kept = [part for part in now.get(name, []) if part in then[name]]
    return kept != [part for part in then[name] if part in kept]


def _is_needed(new: str) -> bool:
    """Whether it is an argument without a default, of something that is called."""
    name, _, part = new.partition(": ")
    owners = {cls.__name__ for cls in PROTOCOLS + CLASSES}
    called = name.endswith("()") or name.rpartition(".")[0] in owners
    return called and bool(re.fullmatch(r"\w+", part)) and name in snapshot()


def test_what_a_package_builds_on_is_as_it_was() -> None:
    then = snapshot()
    now = code()
    compare(now, {name: parts for name, parts in then.items() if not name.endswith(" --json")})


def test_the_json_of_the_commands_is_as_it_was(tmp_path: Path) -> None:
    then = {name: parts for name, parts in snapshot().items() if name.endswith(" --json")}
    compare(commands(tmp_path / "desk"), then)


def test_a_removal_a_change_and_an_addition_are_seen() -> None:
    then = {"a()": ["x", "y=1"]}
    compare({"a()": ["x", "y=1"]}, then)
    for now, word in (
        ({"a()": ["x"]}, "frozen"),
        ({"a()": ["x", "y=2"]}, "frozen"),
        ({"a()": ["y=1", "x"]}, "order"),
        ({}, "frozen"),
        ({"a()": ["x", "y=1", "z=1"]}, "new in the interface"),
    ):
        with pytest.raises(AssertionError, match=word):
            compare(now, then)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        for title, found_ in {**code(), **commands(Path(folder) / "desk")}.items():
            print(f"{title}: {' '.join(found_)}".rstrip())
