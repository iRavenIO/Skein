"""uv.lock must point at public PyPI only."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest

LOCK = Path(__file__).resolve().parents[1] / "uv.lock"
PUBLIC_INDEX = "https://pypi.org/simple"
PUBLIC_FILES = "https://files.pythonhosted.org/"


def _packages() -> list[dict[str, Any]]:
    packages: list[dict[str, Any]] = tomllib.loads(LOCK.read_text(encoding="utf-8"))["package"]
    return packages


def _check_source(package: dict[str, Any]) -> None:
    source = package["source"]
    if "registry" in source:
        assert source["registry"] == PUBLIC_INDEX, package["name"]
    else:
        assert set(source) <= {"editable", "virtual", "directory"}, package["name"]


def test_every_registry_is_public_pypi() -> None:
    for package in _packages():
        _check_source(package)


def test_every_file_comes_from_public_pypi() -> None:
    urls = 0
    for package in _packages():
        files = list(package.get("wheels", []))
        if "sdist" in package:
            files.append(package["sdist"])
        for item in files:
            urls += 1
            assert item["url"].startswith(PUBLIC_FILES), (package["name"], item["url"])
    assert urls > 0


def test_the_checker_rejects_a_private_mirror() -> None:
    private = {"name": "x", "source": {"registry": "https://mirror.example/simple"}}
    with pytest.raises(AssertionError):
        _check_source(private)
