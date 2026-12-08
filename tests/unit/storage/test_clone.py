"""The run store's copy-on-write clone (T11.4): free where it exists, never a full copy."""

import errno
import sys
from pathlib import Path

import pytest

from skein.storage import store as store_module
from skein.storage.store import DirectoryStore


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "project/talk.mp4"
    path.parent.mkdir()
    path.write_bytes(b"0123456789" * 1000)
    return path


def fail(*args: object) -> None:
    raise OSError(errno.EOPNOTSUPP, "Operation not supported")


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_the_fallback_returns_none_and_copies_nothing(
    tmp_path: Path, source: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(store_module, "_ficlone", fail)
    monkeypatch.setattr(store_module, "_clonefile", fail)
    store = DirectoryStore(tmp_path / "run")
    assert store.clone(source, "steps/0002-passes/snapshot/talk.mp4") is None
    assert not (tmp_path / "run/steps/0002-passes/snapshot/talk.mp4").exists()


def test_another_platform_does_not_clone(
    tmp_path: Path, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert DirectoryStore(tmp_path / "run").clone(source, "snap/talk.mp4") is None


def test_a_missing_source_is_no_clone(tmp_path: Path) -> None:
    store = DirectoryStore(tmp_path / "run")
    assert store.clone(tmp_path / "missing.bin", "snap/missing.bin") is None


def test_the_target_stays_inside_the_run(tmp_path: Path, source: Path) -> None:
    with pytest.raises(ValueError):
        DirectoryStore(tmp_path / "run").clone(source, "../outside.bin")


def test_the_linux_clone_uses_ficlone(
    tmp_path: Path, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []

    def ioctl(fd: int, request: int, argument: int) -> int:
        seen.append(request)
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    import fcntl

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(fcntl, "ioctl", ioctl)
    assert DirectoryStore(tmp_path / "run").clone(source, "snap/talk.mp4") is None
    assert seen == [0x40049409]
    assert not (tmp_path / "run/snap/talk.mp4").exists()


def test_a_real_clone_where_the_file_system_has_one(tmp_path: Path, source: Path) -> None:
    store = DirectoryStore(tmp_path / "run")
    cloned = store.clone(source, "snap/talk.mp4")
    if cloned is None:
        pytest.skip("no copy-on-write file system here")
    target = tmp_path / "run" / cloned
    assert target.read_bytes() == source.read_bytes()
    source.write_bytes(b"changed")
    assert target.read_bytes() == b"0123456789" * 1000


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_an_existing_snapshot_is_kept_and_reused(
    tmp_path: Path, source: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    # The engine can stop after a clone and before the journal records it; the line then
    # starts again and asks for the same snapshot, which must not be deleted.
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(store_module, "_ficlone", fail)
    monkeypatch.setattr(store_module, "_clonefile", fail)
    store = DirectoryStore(tmp_path / "run")
    target = tmp_path / "run/steps/0002-passes/snapshot/talk.mp4"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"the earlier snapshot")
    assert store.clone(source, "steps/0002-passes/snapshot/talk.mp4") == (
        "steps/0002-passes/snapshot/talk.mp4"
    )
    assert target.read_bytes() == b"the earlier snapshot"
