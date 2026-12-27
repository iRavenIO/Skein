"""The project as one archive in the run store, for workers that do not share its folder
(docs/16 · Project code). The archive of the same files is the same bytes, so it is sent once."""

from __future__ import annotations

import hashlib
import os
import tarfile
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from skein.model.stores import RemoteRoot
from skein.storage.ignore import files_of

# The built-in step whose job makes the archive.
ARCHIVE_ID = "skein.builtin.project:ArchiveProject"
LOCK_FILE = "uv.lock"
# Never of use elsewhere, whatever `.gitignore` says. `.env` holds secrets: a worker gets those
# from its executor.
LEFT_OUT = frozenset(
    {
        ".git",
        ".runs",
        ".env",
        ".venv",
        "node_modules",
        "__pycache__",
        ".cache",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".import_linter_cache",
        ".DS_Store",
    }
)


@dataclass(frozen=True)
class Archive:
    key: str
    files: int
    size: int  # in bytes


def lock_hash(project: Path) -> str | None:
    """The SHA-256 of `uv.lock`: which packages the project needs. None when there is none."""
    try:
        return hashlib.sha256((project / LOCK_FILE).read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def project_files(project: Path, exclude: Iterable[str] = ()) -> list[Path]:
    """The files that the archive holds. `exclude`: more folders, relative to the project."""
    project = project.resolve()
    more = {project / name for name in exclude}

    def skip(path: Path) -> bool:
        return path.name in LEFT_OUT or path in more or (path / "pyvenv.cfg").is_file()

    return list(files_of(project, skip))


def write_archive(project: Path, target: Path, exclude: Iterable[str] = ()) -> Archive:
    """Write the archive to `target`. Times and owners are left out: only names, contents, links
    and the right to execute count."""
    project = project.resolve()
    files = project_files(project, exclude)
    with tarfile.open(target, "w", format=tarfile.PAX_FORMAT) as tar:
        for path in files:
            name = path.relative_to(project).as_posix()
            entry = tarfile.TarInfo(name)
            if path.is_symlink():
                inside = path.resolve().is_relative_to(project)
                if inside and not os.path.isabs(os.readlink(path)):
                    entry.type, entry.linkname = tarfile.SYMTYPE, os.readlink(path)
                    tar.addfile(entry)
                    continue
                if not path.is_file():
                    if inside:
                        raise ValueError(
                            f"{name} is an absolute link to {os.readlink(path)}: a worker "
                            "elsewhere cannot have it. Make the link relative."
                        )
                    raise ValueError(
                        f"{name} is a link to {os.readlink(path)}, which is no file and not in the "
                        "project: a worker elsewhere cannot have it"
                    )
            found = path.stat()
            entry.size = found.st_size
            entry.mode = 0o755 if found.st_mode & 0o100 else 0o644
            with path.open("rb") as stream:
                tar.addfile(entry, stream)
    with target.open("rb") as stream:
        name = hashlib.file_digest(stream, "sha256").hexdigest()
    return Archive(f"snapshots/{name}.tar", len(files), target.stat().st_size)


def send_archive(remote: RemoteRoot, project: Path, exclude: Iterable[str] = ()) -> Archive:
    """Make the archive and send it, unless the store has it."""
    with tempfile.TemporaryDirectory(prefix="skein-snapshot-") as folder:
        target = Path(folder) / "project.tar"
        archive = write_archive(project, target, exclude)
        if archive.key not in remote.list(archive.key):
            remote.upload(target, archive.key)
    return archive


def fetch_archive(remote: RemoteRoot, key: str, folder: Path) -> None:
    """Unpack the archive with this key into `folder`."""
    with tempfile.TemporaryDirectory(prefix="skein-snapshot-") as temporary:
        source = Path(temporary) / "project.tar"
        try:
            remote.download(key, source)
        except KeyError:
            raise FileNotFoundError(f"the store has no project archive {key}") from None
        folder.mkdir(parents=True, exist_ok=True)
        with tarfile.open(source) as tar:
            tar.extractall(folder, filter="data")
