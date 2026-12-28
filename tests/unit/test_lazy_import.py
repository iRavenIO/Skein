"""`import skein` is light: a worker never loads the planner, the engine or the API."""

import subprocess
import sys

import pytest

import skein

HEAVY = ("skein.api", "skein.planner", "skein.engine")


def python(*args: str) -> "subprocess.CompletedProcess[str]":
    done = subprocess.run([sys.executable, *args], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    return done


def test_the_worker_does_not_load_the_planner_the_engine_or_the_api() -> None:
    code = (
        "import sys, skein.worker.execute, skein.worker.__main__\n"
        "print(*[name for name in sys.modules if name.startswith('skein.')])"
    )
    loaded = python("-c", code).stdout.split()
    assert not [name for name in loaded if name.startswith(HEAVY)]


def test_the_public_names_are_there() -> None:
    code = (
        "import skein\n"
        "assert set(skein.__all__) <= set(dir(skein))\n"
        "from skein import Skein, Result, when\n"
        "from skein.api import Skein as same\n"
        "assert Skein is same and callable(when) and Result(0).code == 0\n"
        "from skein import *\n"
        "assert all(name in globals() for name in skein.__all__)\n"
    )
    python("-c", code)
    assert sorted(dir(skein)) == dir(skein)


def test_an_unknown_name_is_an_attribute_error() -> None:
    assert not hasattr(skein, "no_such_name")


def imported_in(module: str) -> int:
    """The cumulative import time of a module in a fresh interpreter, in microseconds."""
    report = python("-X", "importtime", "-c", f"import {module}").stderr
    for line in reversed(report.splitlines()):
        _, cumulative, name = line.split("|")
        if name.strip() == module:
            return int(cumulative)
    raise AssertionError(f"{module} is not in the report")


def loaded_by(module: str) -> list[str]:
    """The modules of a fresh interpreter that has imported one module."""
    return python("-c", f"import sys, {module}\nprint(*sys.modules)").stdout.split()


def test_the_worker_loads_less_than_the_api() -> None:
    worker = loaded_by("skein.worker.execute")
    assert len(worker) < len(loaded_by("skein.api"))
    assert not [name for name in worker if name.startswith(HEAVY)]


@pytest.mark.speed
def test_worker_import_time() -> None:
    python("-c", "import skein.api, skein.worker.execute")  # compiled files are there
    # The faster of three, so another process on the machine does not decide the result.
    worker = min(imported_in("skein.worker.execute") for _ in range(3))
    api = min(imported_in("skein.api") for _ in range(3))
    line = f"import of the worker: {worker} us, of the API: {api} us"
    print(line)
    assert worker < api, f"speed limit missed: {line}"


def test_a_project_loads_no_test_tool() -> None:
    """The registry loads the executor `remote-test`; pytest is no dependency of skein."""
    code = (
        "import sys\n"
        "from skein.registry.discover import load_executors\n"
        "assert 'remote-test' in load_executors()\n"
        "print(*sys.modules)"
    )
    loaded = python("-c", code).stdout.split()
    assert [name for name in loaded if name.startswith("skein.testing.")] == [
        "skein.testing.remote_executor"
    ]
    assert "pytest" not in loaded


def test_the_names_of_the_test_tools() -> None:
    code = (
        "import skein.testing as t\n"
        "assert all(getattr(t, name) for name in t.__all__)\n"
        "assert not hasattr(t, 'no_such_name')\n"
    )
    python("-c", code)
