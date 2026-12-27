"""The install line of a page: `uv add` with the name of the package, or with its git address."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from skein.registry.package import Package

# `https://host/path`, `ssh://git@host/path` and `git@host:path`. A name and a key are left out.
REMOTE = re.compile(
    r"(?:(?:https|ssh)://(?:[^/@]*@)?|[\w.-]+@)(?P<host>[\w.-]+)(?::\d+)?[:/](?P<path>[\w./-]+?)"
    r"(?:\.git)?/?"
)


def _git(folder: Path, *args: str) -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _repository(package: Package) -> str:
    """`[project.urls] Repository`, or the `origin` of the repository that holds the package."""
    urls = package.pyproject.get("project", {}).get("urls", {})
    if urls.get("Repository"):
        return str(urls["Repository"])
    found = REMOTE.fullmatch(_git(package.folder, "remote", "get-url", "origin"))
    return f"https://{found['host']}/{found['path']}" if found else "<repository>"


def _private(package: Package) -> bool:
    """A classifier `Private :: ...` keeps a package off PyPI."""
    classifiers = package.pyproject.get("project", {}).get("classifiers", [])
    return any(str(item).startswith("Private ::") for item in classifiers)


def install_line(package: Package, cls: type) -> str:
    """With the extra that is named like the module of the class, if there is one."""
    module = cls.__module__.rsplit(".", 1)[-1]
    project = package.pyproject.get("project", {})
    extra = f"[{module}]" if module in project.get("optional-dependencies", {}) else ""
    name = f"{project.get('name', package.folder.name)}{extra}"
    if not _private(package):
        return f'Install: `uv add "{name}"`' if extra else f"Install: `uv add {name}`"
    inside = _git(package.folder, "rev-parse", "--show-prefix").rstrip("/")
    folder = inside or f"packages/{package.folder.name}"
    return f'Install: `uv add "{name} @ git+{_repository(package)}#subdirectory={folder}"`'
