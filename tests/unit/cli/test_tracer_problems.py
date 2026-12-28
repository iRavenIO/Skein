"""A tracer says what is wrong with its settings, for `check` and `run` (docs/18 · Tracer
packages)."""

import json
from pathlib import Path

import pytest

from skein.cli import main

STEP = '''from skein import Result, then


@then("say {x}")
def say(ctx, x):
    """Say."""
    return Result()
'''

TRACER = """from skein import Settings, setting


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
        if endpoint == "boom":
            raise KeyError(token)
        if endpoint == "text":
            return "not a list"
        if endpoint.startswith("http://"):
            return []
        return [f"endpoint {endpoint!r} is not an address,\\nsent with {token!r}"]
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
    monkeypatch.chdir(project)
    return project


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
    ],
)
def test_what_an_address_holds_is_masked(
    endpoint: str, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    traced(root, endpoint)
    (said,) = checked(capsys, 2)
    assert "***" in said and "made-up-password" not in said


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
