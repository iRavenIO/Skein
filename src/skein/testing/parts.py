"""The proof that a run in parts is the same run as a whole one (docs/12 · A run in parts)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from skein.storage.journal import Journal, branch_of

SKIPPED = (".runs", ".logs", ".git", ".venv", "__pycache__")
COMMAND = "import sys; from skein.cli import main; sys.exit(main(sys.argv[1:]))"
TIMEOUT_S = 300
# What a record of `ONCE` says about when and by which run, and not about what was done.
VOLATILE = ("hash", "run", "job", "job_id", "at", "started", "finished", "updated", "expires")
OF_THE_RUN = ("status", "exit_status", "path", "returned", "failed_passes", "settled", "reason")


def parts_conformance(
    flow: str | Path, inputs: Mapping[str, Any] | None = None, root: str | Path = "."
) -> int:
    """Run a flow of the project `root` whole, and in parts: each part is a new process in a new
    folder, to which only `.runs` is carried. Raises `AssertionError` when the two runs differ in
    their context, the outputs of a line, a file of them, the order of the passes, the status or
    a record of `ONCE`; times, ids and paths are not compared. Answers with the number of jobs of
    the run in parts. `flow` is relative to `root`; an input that is no text is given as JSON.
    Both runs call the real steps and drivers of the project, so use fakes."""
    from skein.api import Skein

    name = Path(flow).as_posix()
    given = [
        f"--input={key}={value if isinstance(value, str) else json.dumps(value)}"
        for key, value in (inputs or {}).items()
    ]
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary).resolve()
        whole = _copy(Path(root), base / "whole")
        answer = _part(whole, "start", name, *given)
        run_id = answer["run"]
        assert run_id is not None, f"the whole run did not begin: {answer['output']}"
        expected = _facts(whole, run_id, _part(whole, "end", run_id))

        found = Skein(Path(root)).parts(name)
        assert not found.problems, f"the flow has no parts: {found.problems}"
        stops = [part.to for part in found.parts[:-1]]
        job = _copy(Path(root), base / "job-1")
        answer = _part(job, "start", name, *given, *(["--to", stops[0]] if stops else []))
        run_id, jobs = answer["run"], 1
        assert run_id is not None, f"the run in parts did not begin: {answer['output']}"
        while answer["state"] == "paused":
            assert jobs <= len(found.parts), f"the run does not end: {answer['output']}"
            jobs += 1
            after = _copy(Path(root), base / f"job-{jobs}")
            shutil.copytree(job / ".runs", after / ".runs")
            shutil.rmtree(job)
            job = after
            to = ["--to", stops[jobs - 1]] if jobs <= len(stops) else []
            answer = _part(job, "next", run_id, *to)
        actual = _facts(job, run_id, _part(job, "end", run_id))
    for name_of, value in expected.items():
        assert actual[name_of] == value, (
            f"{name_of} differ.\nwhole: {value}\nin {jobs} parts: {actual[name_of]}"
        )
    return jobs


def _copy(root: Path, to: Path) -> Path:
    """A copy of the project whose store is its own `.runs`, whatever `[store] url` says."""
    shutil.copytree(root, to, ignore=shutil.ignore_patterns(*SKIPPED))
    if (config := to / "skein.toml").is_file():
        config.write_text(_own_store(config.read_text(encoding="utf-8")), encoding="utf-8")
    return to


def _own_store(text: str) -> str:
    """The text of `skein.toml` without `[store] url`, so that the default store is used."""
    table, kept = "", []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("["):
            table = stripped.partition("]")[0].strip("[ ")
        elif re.match({"store": r"url\s*=", "": r"store\.url\s*="}.get(table, "(?!)"), stripped):
            continue
        kept.append(line)
    text = "".join(kept)
    assert "url" not in tomllib.loads(text).get("store", {}), "write [store] url on its own line"
    return text


def _part(folder: Path, *arguments: str) -> dict[str, Any]:
    environ = {k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"}
    done = subprocess.run(
        [sys.executable, "-c", COMMAND, "part", *arguments],
        cwd=folder,
        env=environ,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
    )
    text = done.stdout + done.stderr
    lines = done.stdout.rstrip("\n").split("\n")
    assert lines[-1].startswith("{"), f"skein part {arguments[0]} gave no answer:\n{text}"
    return {**json.loads(lines[-1]), "command": done.returncode, "output": text}


def _facts(folder: Path, run_id: str, end: dict[str, Any]) -> dict[str, Any]:
    """What a run has done, in words that are the same for the same run in another place."""
    from skein.api import Skein

    run = folder / ".runs" / run_id

    jobs = re.compile(re.escape(str(folder.parent)) + r"/(?:whole|job-\d+)")

    def same(value: Any) -> Any:
        if isinstance(value, dict):
            if value.get("root") == "run" and (file := run / str(value.get("$file"))).is_file():
                return f"<file {file.name} {hashlib.sha256(file.read_bytes()).hexdigest()}>"
            return {same(k): same(v) for k, v in value.items() if k != "mtime_ns"}
        if isinstance(value, list):
            return [same(v) for v in value]
        if not isinstance(value, str):
            return value
        value = jobs.sub(lambda _: str(folder), value)  # a path of an earlier job
        path = Path(value)
        within = len(value) < 1000 and path.is_absolute() and path.is_relative_to(folder)
        if within and path.is_file():
            return f"<file {path.name} {hashlib.sha256(path.read_bytes()).hexdigest()}>"
        return value.replace(str(folder), "<project>").replace(run_id, "<run>")

    contexts = {}
    for file in sorted((run / "context").glob("*.json")):
        data = json.loads(file.read_text(encoding="utf-8"))
        data.pop("run_id", None)
        contexts[file.name] = same(data)
    lines: dict[int, tuple[str, int]] = {}
    passes: dict[str, list[int]] = {}
    results: dict[str, list[Any]] = {}
    for record in Journal(run / "journal.jsonl").read():
        if record["type"] == "line.started":
            branch = branch_of(record)
            lines[record["execution"]] = (str(branch), record["line"])
            passes.setdefault(str(branch), []).append(record["line"])
        elif record["type"] == "attempt.finished":
            _, execution, phase, attempt = record["job_id"].rsplit("/", 3)
            if (at := lines.get(int(execution))) is None:
                continue  # a watcher
            result = record["result"]
            key = f"line {at[1]} of branch {at[0]}, {phase} {attempt}"
            results.setdefault(key, []).append(
                same({"code": result.get("code"), "outputs": result.get("outputs")})
            )
    data = json.loads((run / "run.json").read_text(encoding="utf-8"))
    records = [
        same({k: v for k, v in record.items() if k not in VOLATILE})
        for record in Skein(folder).once_records()
    ]
    return {
        "the status": same({name: data.get(name) for name in OF_THE_RUN}),
        "the exit status": (end["state"], end["command"]),
        "the context": contexts,
        "the outputs of the lines": results,
        "the order of the passes": passes,
        "the records of ONCE": sorted(records, key=lambda r: json.dumps(r, sort_keys=True)),
    }
