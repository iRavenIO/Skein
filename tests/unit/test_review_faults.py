"""Faults of the API that are corrected: one test for each."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any

import pytest

from skein.api.naming import _line_feature
from skein.api.notes import engine_failure
from skein.api.skein import Skein
from skein.engine.snapshot import SnapshotError
from skein.env.masking import Masker
from skein.env.resolve import resolve_env
from skein.sdk.driver import Driver, capability
from skein.sdk.fakes import fake
from skein.storage.lock import RunLock
from skein.storage.logs import Console

STEPS = """from skein import when


@when("the printer prints")
def prints(ctx):
    ctx.log.info("printing")
    raise RuntimeError("the printer has no paper")
"""


class Notes(Driver):
    """Notes."""

    @capability(read_only=True)
    def read(self, key: str) -> str:
        """Read a note."""
        raise NotImplementedError


def project(root: Path) -> Skein:
    (root / "steps").mkdir()
    (root / "steps" / "shop.py").write_text(STEPS)
    (root / "skein.toml").write_text("[project]\n")
    (root / "a.skein").write_text("FLOW: a\n\n  WHEN the printer prints\n")
    return Skein(root)


@pytest.fixture
def bare(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The reads and writes of text that name no encoding: the file of the caller and of the
    text. Under a locale that is not UTF-8 each of them is wrong."""
    seen: list[tuple[str, str]] = []

    def watch(name: str, position: int) -> None:
        original = getattr(Path, name)

        def call(self: Path, *args: Any, **kwargs: Any) -> Any:
            if "encoding" not in kwargs and len(args) <= position:
                seen.append((Path(sys._getframe(1).f_code.co_filename).name, self.name))
            return original(self, *args, **kwargs)

        monkeypatch.setattr(Path, name, call)

    watch("read_text", 0)
    watch("write_text", 1)
    return seen


def test_project_and_run_files_are_read_and_written_as_utf8(
    tmp_path: Path, bare: list[tuple[str, str]]
) -> None:
    sk = project(tmp_path)
    run = sk.run("a.skein")
    assert run.id is not None
    run.explain()
    sk.scope_at("a.skein", 3, 1)
    sk.resolve_stop("3", flow="a.skein")
    sk.rerun(run.id, "3", stop=None)
    _line_feature("WHEN the printer prints", tmp_path / "lines")
    (tmp_path / "answers.yaml").write_text("answers:\n  read: x\n", encoding="utf-8")
    fake(Notes, from_yaml=tmp_path / "answers.yaml")
    named = {"naming.py", "skein.py", "controls.py", "stopping.py", "results.py", "fakes.py"}
    named.add("resolve.py")
    assert [(a, b) for a, b in bare if a in named and not b.endswith(".json")] == []


def test_an_env_file_is_utf8_and_may_begin_with_a_byte_order_mark(
    tmp_path: Path, bare: list[tuple[str, str]]
) -> None:
    path = tmp_path / ".env"
    path.write_bytes("\ufeffNAME=é\n".encode())
    assert resolve_env({}, path, {}).variables == {"NAME": "é"}
    assert bare == []


def test_a_failed_copy_of_the_start_releases_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sk = project(tmp_path)
    first = sk.run("a.skein")
    assert first.id is not None
    held: set[int] = set()
    acquire, release = RunLock.acquire, RunLock.release

    def taken(lock: RunLock) -> None:
        acquire(lock)
        held.add(id(lock))

    def given_back(lock: RunLock) -> None:
        held.discard(id(lock))
        release(lock)

    def full(*args: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(RunLock, "acquire", taken)
    monkeypatch.setattr(RunLock, "release", given_back)
    monkeypatch.setattr("skein.api.starting.copy_prefix", full)
    with pytest.raises(OSError, match="No space left"):
        sk.rerun(first.id, "3")
    assert held == set()


def test_a_failure_of_the_engine_is_told_with_the_place_of_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any) -> str:
        raise ZeroDivisionError("division by zero")

    sk = project(tmp_path)
    monkeypatch.setattr("skein.engine.controller.run", broken)
    stream = io.StringIO()
    run = sk.run("a.skein", console=Console(stream))
    assert run.exit_status == 4 and run.dir is not None
    assert run.failure is not None and run.failure.reason == "error"
    log = str(run.dir / "skein.log")
    for part in ("the engine failed", "division by zero", log):
        assert part in run.failure.message
        assert part in stream.getvalue()
    assert "Traceback" in (run.dir / "skein.log").read_text(encoding="utf-8")


def test_a_secret_in_a_failure_of_the_engine_is_masked_before_the_text_is_cut(
    tmp_path: Path,
) -> None:
    secret = "a-long-secret-value"
    stream = io.StringIO()
    error = RuntimeError("x" * 190 + secret)
    found = engine_failure(error, tmp_path / "skein.log", Masker([secret]).mask, Console(stream))
    assert found.message is not None and "***" in found.message
    assert secret[:6] not in found.message + stream.getvalue()


def test_a_secret_in_a_failure_of_the_snapshot_is_masked_in_run_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*args: Any) -> None:
        raise SnapshotError("no access with the-secret-value")

    sk = project(tmp_path)
    monkeypatch.setattr("skein.api.running.snapshot.prepare", refused)
    monkeypatch.setattr(Skein, "store_secrets", lambda self: ["the-secret-value"])
    run = sk.run("a.skein")
    assert run.exit_status == 4 and run.dir is not None and run.failure is not None
    assert run.failure.message == "no access with ***"
    assert "the-secret-value" not in (run.dir / "run.json").read_text(encoding="utf-8")
