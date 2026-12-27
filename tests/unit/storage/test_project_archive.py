"""The project as an archive in the run store (docs/16 · Project code)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from skein.storage.ignore import files_of
from skein.storage.project_archive import (
    fetch_archive,
    lock_hash,
    project_files,
    send_archive,
    write_archive,
)
from skein.testing.stores import MemoryRoot


def write(root: Path, *names: str, text: str = "x") -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def names(root: Path) -> list[str]:
    return [p.relative_to(root.resolve()).as_posix() for p in project_files(root)]


def test_what_is_left_out(tmp_path: Path) -> None:
    write(tmp_path, "skein.toml", "steps/a.py", "config/b.yaml", ".github/x.yml", "uv.lock")
    write(
        tmp_path,
        ".runs/r/run.json",
        ".env",
        ".git/HEAD",
        ".venv/bin/python",
        "env39/pyvenv.cfg",
        "env39/lib/x.py",
        "steps/__pycache__/a.pyc",
        ".mypy_cache/x",
        "node_modules/x/y.js",
    )
    expected = [".github/x.yml", "config/b.yaml", "skein.toml", "steps/a.py", "uv.lock"]
    assert names(tmp_path) == expected
    write(tmp_path, "logs/a.jsonl", "data/runs/r1/run.json")
    left = [p.name for p in project_files(tmp_path, ["logs", "data/runs"])]
    assert len(left) == len(expected)


GITIGNORE = """# a comment
*.log
!keep.log
/build
out/
docs/*.tmp
deep/**/x
**/any/y
tail/**
a?c
[bc]at
[!x]og
\\#odd
trail\\ 
spaces   
sub/dir/
*.py[co]
"""  # noqa: W291
FILES = [
    *("a.log", "keep.log", "s/b.log", "s/keep.log", "build/x", "s/build/x", "out/x", "s/out/x"),
    *("s/t/out", "docs/a.tmp", "docs/s/a.tmp", "deep/x", "deep/a/b/x", "deep/z", "any/y"),
    *("q/any/y", "q/any/z", "tail/a", "tail/b/c", "abc", "s/abc", "abbc", "bat", "hat", "cat"),
    *("dog", "xog", "#odd", "trail ", "trail", "spaces", "sub/dir/f", "s/sub/dir/f", "m.pyc"),
    *("m.py", "nested/in.txt", "nested/b.log", "nested/deeper/c.txt", "nested/only/c.txt"),
    *("plain.txt", "é/ü.txt", "s/#odd", "nested/not/n.log"),
]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
@pytest.mark.parametrize("folder", ["", "s", "nested"])
def test_the_rules_are_those_of_git(tmp_path: Path, folder: str) -> None:
    write(tmp_path, *FILES)
    write(tmp_path, ".gitignore", text=GITIGNORE)
    write(tmp_path, "nested/.gitignore", text="*.txt\n!in.txt\n/only/\n!b.log\n")
    clean = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_GLOBAL": "/dev/null"}
    clean |= {"GIT_CONFIG_NOSYSTEM": "1", "XDG_CONFIG_HOME": str(tmp_path / "none")}
    subprocess.run(["git", "init", "-q", str(tmp_path)], env=clean, check=True)
    root = tmp_path / folder
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
        cwd=root,
        env=clean,
        capture_output=True,
        check=True,
    )
    expected = sorted(name for name in listed.stdout.decode().split("\0") if name)
    found = files_of(root, lambda path: path.name == ".git")
    assert sorted(p.relative_to(root.resolve()).as_posix() for p in found) == expected


def test_the_same_files_are_the_same_archive(tmp_path: Path) -> None:
    for name, when in (("one", 1_000_000_000), ("two", 1_700_000_000)):
        write(tmp_path / name, "b.py", "a/c.txt")
        (tmp_path / name / "b.py").chmod(0o700)
        os.utime(tmp_path / name / "b.py", (when, when))
    one = write_archive(tmp_path / "one", tmp_path / "1.tar")
    assert one == write_archive(tmp_path / "two", tmp_path / "2.tar")
    assert one.files == 2 and one.size == (tmp_path / "1.tar").stat().st_size
    write(tmp_path / "two", "b.py", text="y")
    assert write_archive(tmp_path / "two", tmp_path / "2.tar").key != one.key


def test_an_archive_that_is_there_is_not_sent_again(tmp_path: Path) -> None:
    remote = MemoryRoot("memory://test")
    write(tmp_path / "p", "skein.toml", "steps/a.py")
    (tmp_path / "p/steps/a.py").chmod(0o755)
    first = send_archive(remote, tmp_path / "p")
    assert send_archive(remote, tmp_path / "p") == first
    assert remote.puts == [first.key]
    assert first.key.startswith("snapshots/") and first.key.endswith(".tar")
    fetch_archive(remote, first.key, tmp_path / "q")
    assert names(tmp_path / "q") == ["skein.toml", "steps/a.py"]
    assert os.access(tmp_path / "q/steps/a.py", os.X_OK)
    with pytest.raises(FileNotFoundError, match="no project archive snapshots/none"):
        fetch_archive(remote, "snapshots/none.tar", tmp_path / "r")


def test_links(tmp_path: Path) -> None:
    project = tmp_path / "p"
    write(project, "data/a.txt")
    write(tmp_path, "outside.txt", "folder/x", text="far")
    (project / "near").symlink_to("data/a.txt")
    (project / "same").symlink_to("data")
    (project / "far").symlink_to(tmp_path / "outside.txt")
    write_archive(project, tmp_path / "1.tar")
    with tarfile.open(tmp_path / "1.tar") as tar:
        kinds = {m.name: m.type for m in tar.getmembers()}
        far = tar.extractfile("far")
        assert far is not None and far.read() == b"far"
    link, file = tarfile.SYMTYPE, tarfile.REGTYPE
    assert kinds == {"data/a.txt": file, "near": link, "same": link, "far": file}
    (project / "away").symlink_to(tmp_path / "folder")
    with pytest.raises(ValueError, match="away is a link to .*folder, which is no file"):
        write_archive(project, tmp_path / "2.tar")


def test_the_hash_of_the_lock_file(tmp_path: Path) -> None:
    assert lock_hash(tmp_path) is None
    write(tmp_path, "uv.lock", text="")
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert lock_hash(tmp_path) == empty


def test_an_absolute_link_to_a_folder_of_the_project_is_called_absolute(tmp_path: Path) -> None:
    root = tmp_path / "project"
    write(root, "skein.toml", "data/a.txt")
    (root / "link").symlink_to(root.resolve() / "data")
    with pytest.raises(ValueError, match="is an absolute link to") as said:
        write_archive(root, tmp_path / "a.tar")
    assert "not in the project" not in str(said.value)
