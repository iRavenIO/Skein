"""Compare the time of a run with that of an earlier version: `uv run python
scripts/compare_speed.py v0.7.1`. It runs the sample flow with both, in turns, with a folder as
the store and the `local` executor, and exits 1 when this version is more than 5 % slower."""

from __future__ import annotations

import argparse
import io
import os
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOW = "flows/readiness.skein"
DRIVER = "model=fake:fixtures/model.yaml"
MAIN = "import sys; from skein.cli import main; sys.exit(main())"
LIMIT = 1.05


def unpack(version: str, folder: Path) -> Path:
    """The files of a version, without touching the working tree."""
    done = subprocess.run(["git", "archive", version], cwd=ROOT, capture_output=True, check=True)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
        tar.extractall(folder, filter="data")
    return register(folder)


def copy(folder: Path) -> Path:
    """The files of the working tree."""
    leave = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "src", folder / "src", ignore=leave)
    shutil.copy(ROOT / "pyproject.toml", folder)
    return register(folder)


def register(folder: Path) -> Path:
    """Give the code its own entry points: the installed ones are those of the working tree."""
    project = tomllib.loads((folder / "pyproject.toml").read_text())["project"]
    info = folder / f"src/skein_core-{project['version']}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Name: skein-core\nVersion: {project['version']}\n")
    lines = []
    for group, entries in project["entry-points"].items():
        lines += [f"[{group}]", *(f"{name} = {value}" for name, value in entries.items())]
    (info / "entry_points.txt").write_text("\n".join(lines) + "\n")
    return folder


def timed(source: Path, sample: Path) -> float:
    """The seconds of one run of the sample, by the code of `source`."""
    paths = os.pathsep.join([str(source / "src"), str(sample)])
    env = {**os.environ, "PYTHONPATH": paths}
    command = [sys.executable, "-c", MAIN, "run", FLOW, "--driver", DRIVER]
    started = time.perf_counter()
    done = subprocess.run(command, cwd=sample, env=env, capture_output=True, text=True, check=False)
    seconds = time.perf_counter() - started
    if done.returncode != 0:
        raise SystemExit(f"the run failed:\n{done.stdout}{done.stderr}")
    return seconds


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="a tag or a commit to compare with")
    parser.add_argument("--rounds", type=int, default=20)
    chosen = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="skein-speed-") as name:
        folder = Path(name)
        before = unpack(chosen.version, folder / "before")
        places = {"before": before, "now": copy(folder / "now")}
        sample = before / "examples/skein_sample"
        times: dict[str, list[float]] = {"before": [], "now": []}
        for number in range(chosen.rounds + 1):
            order = list(places) if number % 2 else list(reversed(places))
            for which in order:
                seconds = timed(places[which], sample)
                if number:  # the first round compiles the modules
                    times[which].append(seconds)
    ratios = [now / then for now, then in zip(times["now"], times["before"], strict=True)]
    ratio = statistics.median(ratios)
    for which, found in times.items():
        print(f"{which:7} median {statistics.median(found):.3f} s, best {min(found):.3f} s")
    print(f"now / before: {ratio:.3f} (at most {LIMIT})")
    return 0 if ratio <= LIMIT else 1


if __name__ == "__main__":
    raise SystemExit(main())
