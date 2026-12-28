"""A secret that other code puts into the text of an error, and control characters in a
catalog."""

from __future__ import annotations

import io
import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein, tracing
from skein.cli import main
from skein.registry.catalog import catalog_json
from skein.registry.stores import StoreAccess
from skein.sdk.triggers import ProjectInfo, StartLine
from skein.storage.mirror import StoreSettings
from skein.testing.stores import MemoryRoot, MemoryStore
from skein.worker.__main__ import main as worker

URL = "memory://errors"
SECRET = "made-up-secret-7Q"
STEPS = '''from skein import Result, then


@then("mail {text}", env=["MAIL_KEY:secret"], once="{text}")
def mail(ctx, text):
    """Mail a text."""
    return Result(0)
'''


def project(root: Path, monkeypatch: pytest.MonkeyPatch, toml: str, flow: str) -> Path:
    for name, text in {"skein.toml": toml, "steps/s.py": STEPS, "flows/f.skein": flow}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setenv("MAIL_KEY", SECRET)
    return root


BOXES = '''from skein import Driver, Settings, capability, setting


class Box(Driver):
    @capability(read_only=True)
    def who(self) -> str:
        """Who."""


class HttpBox(Box):
    class Config(Settings):
        token: str | None = setting(None, secret=True, doc="A token.")

    def who(self) -> str:
        return "nobody"
'''


@pytest.fixture
def remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryRoot:
    MemoryStore.roots.pop(URL, None)
    toml = f'[store]\nurl = "{URL}"\nbinding = "box"\n[drivers.box]\nuse = "boxes:HttpBox"\n'
    (tmp_path / "boxes.py").write_text(BOXES, encoding="utf-8")
    flow = "FLOW: f\n  THEN mail hello\n    AS [first]\n    ONCE\n"
    project(tmp_path, monkeypatch, toml, flow)
    monkeypatch.setenv("SKEIN_DRIVERS__BOX__TOKEN", SECRET)
    return MemoryStore.root(URL)


def broken(*_: object, **__: object) -> None:
    raise RuntimeError(f"refused with {SECRET}")


def said(capsys: pytest.CaptureFixture[str]) -> str:
    found = capsys.readouterr()
    return found.out + found.err


@pytest.mark.parametrize("command", [["runs"], ["show", "last"], ["once", "list"]])
def test_a_fault_of_a_store_is_short_and_masked(
    remote: MemoryRoot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
) -> None:
    monkeypatch.setattr(MemoryRoot, "list", broken)
    monkeypatch.setattr(MemoryRoot, "get", broken)
    assert main(command) == 2
    text = said(capsys)
    assert SECRET not in text and "Traceback" not in text
    assert "RuntimeError: refused with ***" in text and "test_error_texts.py:" in text


def test_the_traceback_is_in_the_log_of_the_run(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.status == "passed", run.explain()
    monkeypatch.setattr(MemoryRoot, "get", broken)
    assert main(["show", str(run.id)]) == 0  # what is here can still be read
    log = next(Path(".runs").glob(f"{run.id}/**/skein.log")).read_text(encoding="utf-8")
    assert "Traceback" in log and "in broken" in log and SECRET not in log


@pytest.mark.parametrize(
    ("action", "method", "told"),
    [("forget", "delete", "forgot 1 of 2 records"), ("done", "put", "set to done 1 of 2 records")],
)
def test_once_that_stops_halfway_says_what_was_changed(
    remote: MemoryRoot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    action: str,
    method: str,
    told: str,
) -> None:
    lines = [f"  THEN mail {word}\n    AS [{word}]\n    ONCE\n" for word in ("hello", "bye")]
    flow = "FLOW: f\n" + "".join(lines)
    Path("flows/f.skein").write_text(flow, encoding="utf-8")
    first_run = Skein(".").run("flows/f.skein")
    assert first_run.status == "passed", first_run.explain()
    found = Skein(".").once_records()
    assert len(found) == 2
    if action == "done":  # only a record that is not done can be set to done
        for key in remote.list("once/"):
            if key.endswith(".json"):
                data = json.loads(remote.get(key)) | {"state": "started", "lost": True}
                remote.put(key, json.dumps(data).encode())
    which = found[0]["key"][0]
    real = getattr(MemoryRoot, method)
    first: list[str] = []

    def second_fails(self: MemoryRoot, key: str, *args: object, **named: object) -> object:
        record = next((one["hash"] for one in found if one["hash"] in key), None)
        if record is not None:
            first.append(record) if not first else None
            if record != first[0]:
                raise RuntimeError(f"refused with {SECRET}")
        return real(self, key, *args, **named)

    monkeypatch.setattr(MemoryRoot, method, second_fails)
    assert main(["once", action, which, "--yes"]) == 2
    text = said(capsys)
    assert told in text and first[0] in text and "cannot be read" not in text
    assert SECRET not in text


class Writer:
    name = "own"

    def listen(self, starts: Sequence[StartLine], on_event: object) -> None:
        raise NotImplementedError

    def accepts(self, start: StartLine) -> bool:
        return True

    def write(self, starts: Sequence[StartLine], info: ProjectInfo) -> dict[str, str]:
        raise RuntimeError(f"cannot sign with {SECRET}")


class Asking(Writer):
    def accepts(self, start: StartLine) -> bool:
        raise RuntimeError(f"cannot sign with {SECRET}")


@pytest.mark.parametrize("writer", [Writer, Asking])
def test_the_error_of_a_trigger_writer_is_masked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, writer: type[Writer]
) -> None:
    flow = "FLOW: f\n  START every 1 hour\n  THEN mail hello\n"
    project(tmp_path, monkeypatch, '[project]\nname = "shop"\n', flow)
    entry = SimpleNamespace(name="own", load=lambda: writer)
    monkeypatch.setattr("skein.sdk.triggers.entry_points", lambda group: [entry])
    found = Skein(".").triggers()
    text = " ".join(problem.message for problem in found.problems)
    assert "cannot sign with ***" in text and SECRET not in text


DRIVER = """import os

raise RuntimeError("no login with " + os.environ["THE_TOKEN"])
"""


@pytest.mark.parametrize(
    ("toml", "variable"),
    [
        ('env = {TOKEN = "THE_TOKEN"}\n', "THE_TOKEN"),
        ("", "SKEIN_DRIVERS__API__TOKEN"),
    ],
)
def test_check_masks_the_error_of_a_driver_that_cannot_be_imported(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    toml: str,
    variable: str,
) -> None:
    project(
        tmp_path,
        monkeypatch,
        f'[drivers.api]\nuse = "apis_{variable}:Api"\n{toml}',
        "FLOW: f\n  THEN mail hello\n",
    )
    source = DRIVER.replace("THE_TOKEN", variable)
    (tmp_path / f"apis_{variable}.py").write_text(source, encoding="utf-8")
    monkeypatch.setenv(variable, SECRET)
    assert main(["check", "--json"]) == 2
    text = said(capsys)
    assert "no login with ***" in text, text
    assert SECRET not in text


def test_the_json_catalog_escapes_control_characters() -> None:
    text = catalog_json([{"doc": "a\x9bb\u202ec"}])
    assert "\x9b" not in text and "\u202e" not in text
    assert "a\\u009bb\\u202ec" in text


def test_export_masks_the_error_of_a_store_that_does_not_open(
    remote: MemoryRoot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.status == "passed", run.explain()
    opened = MemoryStore.open
    times: list[None] = []

    def second_fails(self: MemoryStore, url: str, settings: Mapping[str, Any]) -> object:
        times.append(None)
        if len(times) > 1:  # `show` opens the store first, then `export` itself
            broken()
        return opened(self, url, settings)

    monkeypatch.setattr(MemoryStore, "open", second_fails)
    assert main(["export", str(run.id), str(tmp_path / "out")]) != 0
    text = said(capsys)
    assert len(times) > 1 and "refused with ***" in text and SECRET not in text


@pytest.mark.parametrize("method", ["get", "put", "delete", "list"])
@pytest.mark.parametrize("command", ["run", "resume", "rerun"])
def test_a_fault_of_a_store_ends_a_run_command_without_the_secret(
    remote: MemoryRoot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
    method: str,
) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.status == "passed", run.explain()
    shutil.rmtree(".runs")  # so that `resume` and `rerun` read the run from the store
    said(capsys)
    asked: list[str] = []

    def fails(*_: object, **__: object) -> None:
        asked.append(method)
        broken()

    monkeypatch.setattr(MemoryRoot, method, fails)
    words = {
        "run": ["run", "flows/f.skein"],
        "resume": ["resume", str(run.id)],
        "rerun": ["rerun", str(run.id), "--from", "2"],
    }[command]
    status = main(words)
    text = said(capsys)
    logs = "".join(p.read_text(encoding="utf-8") for p in Path(".runs").glob("*/skein.log"))
    assert SECRET not in text + logs and "Traceback (most recent" not in text
    assert status in (0, 1, 2, 4), text  # docs/11: nothing ends as an uncaught error
    if command == "resume" and method in ("get", "list"):
        assert status == 2 and "R006" in text and "refused with ***" in text, text


@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_an_interrupt_in_a_store_passes(
    remote: MemoryRoot, monkeypatch: pytest.MonkeyPatch, stop: type[BaseException]
) -> None:
    def interrupted(*_: object, **__: object) -> None:
        raise stop

    monkeypatch.setattr(MemoryRoot, "list", interrupted)
    with pytest.raises(stop):
        StoreAccess(URL).open({}).list("")


def test_check_masks_a_secret_that_a_step_declares(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    toml = '[project]\nname = "shop"\n'
    project(tmp_path, monkeypatch, toml, "FLOW: f\n  THEN mail hello\n")
    (tmp_path / "steps/t.py").write_text(
        'import os\n\nraise RuntimeError("no login with " + os.environ["MAIL_KEY"])\n',
        encoding="utf-8",
    )
    assert main(["check", "--json"]) == 2
    text = said(capsys)
    assert "no login with ***" in text and SECRET not in text


@pytest.mark.parametrize(
    ("variable", "value", "masked"),
    [
        ("REGION", "eu-west", False),
        ("VERBOSE", "true", False),
        ("FORMAT", "json", False),
        ("STARTED", "2026-12-28T10:00:00", False),
        ("HOME_FOLDER", "/srv/app2/cache", False),
        ("ENDPOINT", "https://api2.example.com/v1", False),
        ("AUTHOR", "somebody else", False),
        ("API_KEY", "abcd", True),
        ("LOGIN_PWD", "letmein", True),
        ("ENDPOINT", "https://ann:pw@example.com", True),
        ("SEED", "q7Xb29kLm4Rt", True),
    ],
)
def test_without_a_contract_the_name_or_the_value_tells_of_a_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
    value: str,
    masked: bool,
) -> None:
    module = f"apis_{tmp_path.name}".replace("-", "_").replace("[", "_").replace("]", "_")
    toml = f'[drivers.api]\nuse = "{module}:Api"\nenv = {{{variable} = "{variable}"}}\n'
    project(tmp_path, monkeypatch, toml, "FLOW: f\n  THEN mail hello\n")
    (tmp_path / f"{module}.py").write_text(
        f'import os\n\nraise RuntimeError("<" + os.environ["{variable}"] + ">")\n',
        encoding="utf-8",
    )
    monkeypatch.setenv(variable, value)
    assert main(["check", "--json"]) == 2
    text = said(capsys)
    assert ("<***>" if masked else f"<{value}>") in text, text


@pytest.mark.parametrize(("action", "method"), [("forget", "delete"), ("done", "put")])
def test_once_that_stops_in_the_first_record(
    remote: MemoryRoot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    action: str,
    method: str,
) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.status == "passed", run.explain()
    (found,) = Skein(".").once_records()
    if action == "done":
        for key in remote.list("once/"):
            if key.endswith(".json"):
                data = json.loads(remote.get(key)) | {"state": "started", "lost": True}
                remote.put(key, json.dumps(data).encode())
    real = getattr(MemoryRoot, method)

    def fails_after(self: MemoryRoot, key: str, *args: object, **named: object) -> None:
        real(self, key, *args, **named)
        if found["hash"] in key:
            broken()

    monkeypatch.setattr(MemoryRoot, method, fails_after)
    assert main(["once", action, found["key"][0], "--yes"]) == 2
    text = said(capsys)
    assert f"{found['hash']} may be changed in part" in text, text
    assert "cannot be read" not in text and SECRET not in text


@pytest.mark.parametrize(("method", "status"), [("get", 2), ("list", 2), ("put", 3)])
def test_a_worker_that_syncs_says_that_the_store_failed(
    remote: MemoryRoot,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    method: str,
    status: int,
) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.status == "passed", run.explain()
    held = StoreSettings({}, {"token": "SKEIN_DRIVERS__BOX__TOKEN"}).env()
    for name, value in held.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(MemoryRoot, method, broken)
    job = f"{run.id}/steps/0001-first/attempt-1"
    words = ["--store", URL, "--access", "sync", "--job", job, "--project", "."]
    assert worker(words) == status
    text = said(capfd)
    assert "refused with ***" in text and SECRET not in text and "Traceback" not in text


@pytest.mark.parametrize(
    "variable",
    [
        "SKEIN_DRIVERS__API__AUTH__VALUE",
        "SKEIN_DRIVERS__API__API_KEYS",
        "SKEIN_DRIVERS__API__TOKENS",
        "SKEIN_DRIVERS__API__SECRETS__FIRST",
        "SKEIN_DRIVERS__API__PASSPHRASE",
        "SKEIN_DRIVERS__API__CREDS",
        "SKEIN_DRIVERS__API__BEARER",
    ],
)
def test_every_part_of_a_variable_name_can_tell_of_a_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
) -> None:
    module = f"apis_{variable}"
    project(tmp_path, monkeypatch, f'[drivers.api]\nuse = "{module}:Api"\n', "FLOW: f\n")
    (tmp_path / f"{module}.py").write_text(
        f'import os\n\nraise RuntimeError("<" + os.environ["{variable}"] + ">")\n',
        encoding="utf-8",
    )
    monkeypatch.setenv(variable, "shortword")
    assert main(["check", "--json"]) == 2
    text = said(capsys)
    assert "<***>" in text and "shortword" not in text, text


@pytest.mark.parametrize("method", ["get", "list"])
def test_show_says_that_the_store_did_not_answer(
    remote: MemoryRoot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    method: str,
) -> None:
    run = Skein(".").run("flows/f.skein")
    assert run.status == "passed", run.explain()
    assert main(["show", str(run.id), "--json"]) == 0
    before = capsys.readouterr()
    assert before.err == ""
    monkeypatch.setattr(MemoryRoot, method, broken)
    assert main(["show", str(run.id), "--json"]) == 0
    after = capsys.readouterr()
    assert after.out == before.out
    assert after.err.count("\n") == 1 and "did not answer" in after.err and SECRET not in after.err


def test_the_tracer_process_shows_no_traceback_of_a_store(
    remote: MemoryRoot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    given = {"secrets": [SECRET], "folder": str(tmp_path / "run")}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(given) + "\n"))
    monkeypatch.setattr(MemoryStore, "open", broken)
    assert tracing.main(["--store", URL, "--run", "r"]) == 1
    text = said(capsys)
    assert "refused with ***" in text and SECRET not in text
