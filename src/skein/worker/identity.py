"""What code a step runs, for the key of the result cache (docs/05 · The result cache)."""

from __future__ import annotations

import ast
import functools
import hashlib
import json
import sys
from collections.abc import Iterator
from importlib import metadata
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from skein.sdk.step import Step

INSTALLED = ("site-packages", "dist-packages")


def code_identity(step_cls: type[Step], project: Path) -> dict[str, Any]:
    """The code a step runs: a project step by the hash of its file and of every project
    file it imports, directly or not; a package step by its distribution and version, with
    the hashes of its files when it is installed as editable; a built-in step by the version
    of Skein."""
    module = step_cls.__module__
    file = Path(str(getattr(sys.modules.get(module), "__file__", None) or "")).resolve()
    if module.split(".")[0] == "skein":
        return {"skein": metadata.version("skein-core")}
    if _is_project_file(file, project.resolve()):
        return {"files": _project_files(file, project.resolve())}
    found = _distribution(module.split(".")[0], file)
    if found is None:
        return {"files": {str(file): _hash(file)}}
    identity: dict[str, Any] = {"dist": found.name, "version": found.version}
    if _editable_folder(found) is not None:
        package = _package_folder(file)
        identity["files"] = {
            path.relative_to(package.parent).as_posix(): _hash(path)
            for path in sorted(package.rglob("*.py"))
        }
    return identity


def _hash(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _is_project_file(file: Path, root: Path) -> bool:
    """Whether a file is code of the project; a virtual environment inside it is not."""
    return (
        file.is_file()
        and file.is_relative_to(root)
        and not any(part in INSTALLED for part in file.relative_to(root).parts)
    )


def _project_files(file: Path, root: Path) -> dict[str, str]:
    """relative path -> hash, for the step's file (first) and what it imports."""
    found: dict[str, str] = {}
    waiting = [file]
    while waiting:
        path = waiting.pop(0)
        name = path.relative_to(root).as_posix()
        if name in found:
            continue
        found[name] = _hash(path)
        waiting += _imported(path, root)
    return found


def _imported(file: Path, root: Path) -> Iterator[Path]:
    """The project files that the import statements of a file name, wherever they stand."""
    package = file.relative_to(root).parent.parts
    for node in ast.walk(ast.parse(file.read_bytes())):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            above = package[: len(package) - node.level + 1] if node.level else ()
            base = ".".join((*above, *([node.module] if node.module else [])))
            # `from a import b`: b is a name of the module a, or a module of the package a.
            names = [base, *(f"{base}.{alias.name}".lstrip(".") for alias in node.names)]
        for name in names:
            yield from _module_files(name, root)


def _module_files(name: str, root: Path) -> Iterator[Path]:
    """The files that importing a module runs: its own and the `__init__.py` above it."""
    parts = [part for part in name.split(".") if part]
    for count in range(1, len(parts) + 1):
        place = root.joinpath(*parts[:count])
        candidates = [place / "__init__.py", place.with_suffix(".py")]
        # A module of the project that is found through another entry of `sys.path`.
        loaded = getattr(sys.modules.get(".".join(parts[:count])), "__file__", None)
        if loaded:
            candidates.append(Path(loaded).resolve())
        yield from (path for path in candidates if _is_project_file(path, root))


@functools.cache
def _distribution(top: str, file: Path) -> metadata.Distribution | None:
    """The distribution a module belongs to. An editable one lists no files, and several
    can share the top-level name of a namespace package."""
    for found in metadata.distributions():
        folder = _editable_folder(found)
        if folder is not None and file.is_relative_to(folder):
            return found
    names = sorted(set(metadata.packages_distributions().get(top, ())))
    for name in names:
        found = metadata.distribution(name)
        if any(Path(str(found.locate_file(f))).resolve() == file for f in found.files or ()):
            return found
    return metadata.distribution(names[0]) if names else None


def _editable_folder(found: metadata.Distribution) -> Path | None:
    text = found.read_text("direct_url.json")
    data = json.loads(text) if text else {}
    if not data.get("dir_info", {}).get("editable"):
        return None
    return Path(unquote(urlparse(data["url"]).path)).resolve()


def _package_folder(file: Path) -> Path:
    """The topmost regular package that holds a file."""
    folder = file.parent
    while (folder.parent / "__init__.py").is_file():
        folder = folder.parent
    return folder
