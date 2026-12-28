"""A secret that other code puts into the text of an error, and control characters in a
catalog."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from skein import Skein
from skein.cli import main
from skein.registry.catalog import catalog_json
from skein.sdk.triggers import ProjectInfo, StartLine
from skein.testing.stores import MemoryRoot, MemoryStore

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
        key: str | None = setting(None, secret=True, doc="A key.")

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
    monkeypatch.setenv("SKEIN_DRIVERS__BOX__KEY", SECRET)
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
    run = Skein(".").run("flows/f.skein", executor="inline")
    assert run.status == "passed", run.explain()
    monkeypatch.setattr(MemoryRoot, "get", broken)
    assert main(["show", str(run.id)]) == 2
    assert "the traceback is in" in said(capsys)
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
    first_run = Skein(".").run("flows/f.skein", executor="inline")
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
