"""A tracer says what is wrong with its settings, for `check` and `run` (docs/18 · Tracer
packages)."""

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

import pytest

from skein.cli import main
from skein.engine import exporter

STEP = '''from skein import Result, then


@then("say {x}")
def say(ctx, x):
    """Say."""
    return Result()
'''

TRACER = """import os
import subprocess
import sys
import time

from skein import Settings, setting


class Mute(Exception):
    def __str__(self):
        raise RuntimeError


class Remote:
    name = "remote"

    class Config(Settings):
        endpoint: str = "http://localhost:4318"
        token: str = setting(secret=True)
        retries: int = 1

    def export(self, spans, settings):
        pass

    def problems(self, settings):
        endpoint, token = settings["endpoint"], settings.get("token", "")
        if endpoint == "never":
            if os.environ.get("MARK"):
                sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
                with open(os.environ["MARK"] + ".new", "w") as mark:
                    mark.write(f"{os.getpid()} {sleeper.pid}")
                os.replace(os.environ["MARK"] + ".new", os.environ["MARK"])
            while True:
                time.sleep(1)
        if endpoint == "huge":
            return ["x" * 20_000_000]
        if endpoint == "many":
            return ["a text"] * 1_000_000
        if endpoint == "cut":
            return ["y" * 290 + token + "z" * 100]
        if endpoint == "exit":
            sys.exit(9)
        if endpoint == "gone":
            os._exit(9)
        if endpoint == "mute":
            raise Mute()
        if endpoint == "prints":
            print(token)
            print(token, file=sys.stderr, flush=True)
            os.write(1, token.encode())
        if endpoint == "boom":
            raise KeyError(token)
        if endpoint == "text":
            return "not a list"
        if endpoint.startswith("http://"):
            return []
        return [f"endpoint {endpoint!r} is not an address,\\nsent with {token!r}"]


class Property(Remote):
    @property
    def problems(self):
        raise LookupError("a faulty property")


class Without:
    name = "remote"
    Config = Remote.Config

    def export(self, spans, settings):
        pass
"""

TOKEN = "made-up-token-123"


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "project"
    package = tmp_path / "package"
    info = package / "remote_tracer-1.dist-info"
    for folder in (project / "steps", project / "flows", info):
        folder.mkdir(parents=True)
    (info / "METADATA").write_text("Name: remote-tracer\nVersion: 1\n")
    (info / "entry_points.txt").write_text("[skein.tracers]\nremote = remote_tracer:Remote\n")
    (package / "remote_tracer.py").write_text(TRACER)
    (project / "steps/s.py").write_text(STEP)
    (project / "flows/f.skein").write_text("FLOW: F\n  THEN say a\n")
    monkeypatch.syspath_prepend(str(package))
    monkeypatch.setenv("PYTHONPATH", str(package))
    monkeypatch.delenv("SKEIN_SERVICES__TRACING__TOKEN", raising=False)
    # No answer may be lost to a busy machine.
    monkeypatch.setattr(exporter, "CHECK_WAIT_S", 600.0)
    monkeypatch.chdir(project)
    return project


def installed(root: Path, name: str) -> None:
    info = root.parent / "package/remote_tracer-1.dist-info"
    (info / "entry_points.txt").write_text(f"[skein.tracers]\nremote = remote_tracer:{name}\n")


def traced(root: Path, endpoint: str, more: str = "") -> None:
    table = f'[tracing]\nuse = "remote"\nendpoint = "{endpoint}"\n{more}'
    (root / "skein.toml").write_text(f"# the project\n\n{table}")


def checked(capsys: pytest.CaptureFixture[str], status: int) -> list[str]:
    assert main(["check", "--json"]) == status
    found = json.loads(capsys.readouterr().out)["problems"]
    return [p["message"] for p in found if p["severity"] == "error"]


def test_check_reports_each_text_at_the_table(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    traced(root, "localhost:4318")
    assert main(["check", "--json"]) == 2
    found = json.loads(capsys.readouterr().out)["problems"]
    (problem,) = [p for p in found if p["severity"] == "error"]
    assert (problem["file"], problem["line"]) == (str(root / "skein.toml"), 3)
    assert problem["message"] == (
        "the tracer remote: endpoint 'localhost:4318' is not an address, sent with ''"
    )


def test_a_secret_that_is_not_set_is_only_a_warning(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    traced(root, "http://localhost:4318")
    assert main(["check", "--json"]) == 0
    (found,) = json.loads(capsys.readouterr().out)["problems"]
    assert (found["code"], found["severity"]) == ("C003", "warning")


def test_a_secret_is_masked(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, "localhost:4318")
    (said,) = checked(capsys, 2)
    assert said.endswith("sent with '***'") and TOKEN not in said


@pytest.mark.parametrize(
    "endpoint",
    [
        "me:made-up-password@localhost:4318",
        "ftp://made-up-password@localhost",
        "localhost:4318?key=made-up-password&n=1",
        "ftp://me:made-up/password@h",
        "ftp://me:made-up#password@h",
        "ftp://me:made-up?password@h",
        "http:/me:made-up-password@h",
        "ftp://h?made-up-password",
        "ftp://h/#token=made-up-password",
    ],
)
def test_what_an_address_holds_is_masked(
    endpoint: str, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    traced(root, endpoint)
    (said,) = checked(capsys, 2)
    assert "***" in said and "made-up" not in said and "password" not in said


@pytest.mark.parametrize(
    ("endpoint", "said"), [("boom", "KeyError: '***'"), ("text", "TypeError: problems must")]
)
def test_an_error_inside_is_a_problem(
    endpoint: str,
    said: str,
    root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, endpoint)
    assert main(["check"]) == 2
    captured = capsys.readouterr()
    written = captured.out + captured.err
    assert "cannot check its settings" in written and said in written
    assert "Traceback" not in written and TOKEN not in written


def test_a_wrong_setting_is_reported_alone(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    traced(root, "localhost:4318", 'retries = "many"\n')
    (said,) = checked(capsys, 2)
    assert "retries" in said


def test_run_warns_before_the_first_step_and_goes_on(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, "localhost:4318")
    assert main(["run", "flows/f.skein"]) == 0
    captured = capsys.readouterr()
    written = captured.out + captured.err
    warning = "warning: the tracer remote: endpoint 'localhost:4318' is not an address, sent with"
    assert written.count(warning) == 1
    assert written.index(warning) < written.index("line 2")
    assert TOKEN not in written
    (log,) = root.rglob("skein.log")
    assert "is not an address" in log.read_text() and TOKEN not in log.read_text()


@pytest.mark.parametrize(
    ("endpoint", "said"),
    [
        ("exit", "SystemExit: 9"),
        ("gone", "its process ended with status 9"),
        ("mute", "it cannot check its settings: Mute"),
    ],
)
def test_a_method_that_ends_wrong(
    endpoint: str,
    said: str,
    root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, endpoint)
    (found,) = checked(capsys, 2)
    assert said in found
    assert main(["run", "flows/f.skein"]) == 0
    assert said in capsys.readouterr().out


def test_a_property_that_raises(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    installed(root, "Property")
    traced(root, "localhost:4318")
    (found,) = checked(capsys, 2)
    assert found.endswith("it cannot check its settings: LookupError: a faulty property")
    assert main(["run", "flows/f.skein"]) == 0


def test_a_method_that_never_ends(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exporter, "CHECK_WAIT_S", 0.5)
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, "never")
    assert main(["check", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)["problems"]
    said = "its settings could not be checked: no answer within 0.5 s"
    assert {p["severity"] for p in found} == {"warning"}
    assert any(said in p["message"] for p in found)
    assert main(["run", "flows/f.skein"]) == 0
    assert said in capsys.readouterr().out


def test_what_it_prints_is_thrown_away(
    root: Path, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, "prints")
    assert main(["check", "--json"]) == 2
    captured = capfd.readouterr()
    assert json.loads(captured.out)["ok"] is False
    assert TOKEN not in captured.out + captured.err


@pytest.mark.parametrize("use", ["", "Without"])
def test_no_process_without_the_method(
    use: str, root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)

    def started(*args: object) -> None:
        raise AssertionError("a process for the check")

    monkeypatch.setattr("skein.api.tracing.check_settings", started)
    if use:
        installed(root, use)
        traced(root, "localhost:4318")
    else:
        (root / "skein.toml").write_text("")
    assert checked(capsys, 0) == []
    assert main(["run", "flows/f.skein"]) == 0


def waited(done: Callable[[], bool]) -> None:
    limit = time.monotonic() + 600
    while not done():
        assert time.monotonic() < limit
        time.sleep(0.05)


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


CHECK = [sys.executable, "-m", "skein.tracing", "--check", "remote"]
PARENT = """import os
from skein.engine import exporter
exporter.CHECK_WAIT_S = 600.0
exporter.check_settings("remote", {"endpoint": "never"}, [], os.environ, ".")
"""


@pytest.mark.parametrize("ended", ["pipe", "parent"])
def test_the_check_ends_with_its_parent(
    ended: str, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mark = root / "mark"
    monkeypatch.setenv("MARK", str(mark))
    command = CHECK if ended == "pipe" else [sys.executable, "-c", PARENT]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, start_new_session=True)
    pids: list[int] = []
    try:
        assert process.stdin is not None
        if ended == "pipe":
            given = {"settings": {"endpoint": "never"}, "secrets": []}
            process.stdin.write((json.dumps(given) + "\n").encode())
            process.stdin.flush()
        waited(mark.exists)
        pids = [int(pid) for pid in mark.read_text().split()]
        if ended == "pipe":
            process.stdin.close()
        else:
            process.kill()
        assert process.wait(600) == -signal.SIGKILL
        waited(lambda: all(map(gone, pids)))
    finally:
        for pid in [process.pid, *pids]:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        process.wait()


@pytest.mark.parametrize(
    ("endpoint", "count", "last"),
    [("huge", 1, "xxx..."), ("many", 21, "and 999980 more"), ("cut", 1, "")],
)
def test_the_answer_has_a_limit(
    endpoint: str,
    count: int,
    last: str,
    root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__TOKEN", TOKEN)
    traced(root, endpoint)
    said = checked(capsys, 2)
    assert len(said) == count and said[-1].endswith(last)
    assert max(map(len, said)) < 350 and "made-up" not in "".join(said)
    assert main(["run", "flows/f.skein"]) == 0
    written = capsys.readouterr().out
    assert len(written) < 10_000 and "made-up" not in written
