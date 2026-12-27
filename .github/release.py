"""Build the packages of this repository, and look at PyPI before they are published.

    python .github/release.py build <tag>    # into dist/
    python .github/release.py check          # what PyPI has, after `build`
    python .github/release.py notes <tag>    # the entry of the changelog, for the release on GitHub

It needs Python 3.11, and `uv` to build. It uploads nothing.
"""

import email
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
WAIT = 45 * 60  # seconds; the packages of another repository may be on their way


def newest_change() -> str:
    """The version of the first entry of the changelog that has a number."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(r"^## (\d+\.\d+\.\d+)\b", text, flags=re.M)
    return found[1] if found else ""


def notes(tag: str) -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    found = re.search(rf"^## {re.escape(tag)}\b[^\n]*\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    if not found:
        sys.exit(f"CHANGELOG.md has no entry for {tag}")
    print(found[1].strip())
    print(
        f"\nInstall: `pip install skein-core=={tag}`. Documentation: https://skein.iraven.io/docs/"
    )


def build(tag: str) -> None:
    if newest_change() != tag:
        sys.exit(f"the tag is {tag}, and the newest entry of CHANGELOG.md is {newest_change()}")
    packages = sorted(path.parent for path in ROOT.glob("packages/*/pyproject.toml"))
    for package in packages or [ROOT]:
        project = tomllib.loads((package / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        if not packages and project["version"] != tag:
            sys.exit(f"the tag is {tag}, and the version in pyproject.toml is {project['version']}")
        subprocess.run(
            ["uv", "build", "-q", "--no-sources", "--out-dir", str(DIST), str(package)], check=True
        )
        print(project["name"], project["version"])
    for wheel in DIST.glob("*.whl"):
        if not wheel.name.endswith("-none-any.whl"):
            # It has a part compiled for this machine. The source is published, and the install
            # compiles it.
            wheel.unlink()


def released(name: str) -> dict[str, list[dict[str, Any]]]:
    """The files of each version on PyPI; nothing when the package is not there."""
    request = urllib.request.Request(
        f"https://pypi.org/pypi/{name}/json", headers={"Cache-Control": "no-cache"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            return dict(json.load(answer)["releases"])
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {}
        raise


def members(name: str, data: bytes) -> dict[str, bytes]:
    """The files of a package file: a wheel, or a source archive without its outer folder."""
    if name.endswith(".whl"):
        with zipfile.ZipFile(io.BytesIO(data)) as wheel:
            return {path: wheel.read(path) for path in wheel.namelist()}
    with tarfile.open(fileobj=io.BytesIO(data)) as source:
        return {
            member.name.partition("/")[2]: opened.read()
            for member in source.getmembers()
            if (opened := source.extractfile(member))
        }


def metadata(files: dict[str, bytes]) -> bytes:
    path = next(p for p in files if p == "PKG-INFO" or p.endswith(".dist-info/METADATA"))
    return files[path]


def contents(name: str, data: bytes) -> dict[str, bytes]:
    """The files, without what names the tool that built them."""
    files = members(name, data)
    for path in list(files):
        if path.endswith((".dist-info/WHEEL", ".dist-info/RECORD")):
            del files[path]
        elif path == "PKG-INFO" or path.endswith(".dist-info/METADATA"):
            files[path] = re.sub(rb"^Metadata-Version: .*\n", b"", files[path])
    return files


def same(file: dict[str, Any], name: str, data: bytes) -> bool:
    if file["digests"]["sha256"] == hashlib.sha256(data).hexdigest():
        return True
    with urllib.request.urlopen(file["url"], timeout=60) as answer:
        return contents(name, answer.read()) == contents(name, data)


def check() -> None:
    built: set[str] = set()
    needed: set[str] = set()
    for path in sorted([*DIST.glob("*.whl"), *DIST.glob("*.tar.gz")]):
        data = path.read_bytes()
        page = email.message_from_bytes(metadata(members(path.name, data)))
        built.add(page["Name"])
        for line in page.get_all("Requires-Dist") or []:
            name = line.split(";")[0].split("[")[0].split(">")[0].split("=")[0].split("<")[0]
            if name.strip().startswith("skein-"):
                needed.add(name.strip())
        for file in released(page["Name"]).get(page["Version"], []):
            if file["filename"] == path.name and not same(file, path.name, data):
                sys.exit(f"{path.name} is on PyPI with other content: raise its version")
    end = time.monotonic() + WAIT
    for name in sorted(needed - built):
        while not released(name):
            if time.monotonic() > end:
                sys.exit(
                    f"{name} is not on PyPI: publish its repository first, then run this again"
                )
            print(f"waiting for {name}", flush=True)
            time.sleep(30)
    print(f"{len(built)} packages are ready")


if __name__ == "__main__":
    if sys.argv[1:2] == ["build"] and len(sys.argv) == 3:
        build(sys.argv[2])
    elif sys.argv[1:] == ["check"]:
        check()
    elif sys.argv[1:2] == ["notes"] and len(sys.argv) == 3:
        notes(sys.argv[2])
    else:
        sys.exit(__doc__)
