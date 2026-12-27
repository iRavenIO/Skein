"""Build the packages of this repository, and look at PyPI before they are published.

    python .github/release.py build <tag>    # into dist/
    python .github/release.py check          # what PyPI has, after `build`

It needs Python 3.11, and `uv` to build. It uploads nothing.
"""

import email
import hashlib
import io
import json
import re
import subprocess
import sys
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


def contents(wheel: bytes) -> dict[str, bytes]:
    """The files of a wheel, without what names the tool that built it."""
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    for name in list(files):
        if name.endswith((".dist-info/WHEEL", ".dist-info/RECORD")):
            del files[name]
        elif name.endswith(".dist-info/METADATA"):
            files[name] = re.sub(rb"^Metadata-Version: .*\n", b"", files[name])
    return files


def same(file: dict[str, Any], wheel: bytes) -> bool:
    if file["digests"]["sha256"] == hashlib.sha256(wheel).hexdigest():
        return True
    with urllib.request.urlopen(file["url"], timeout=60) as answer:
        return contents(answer.read()) == contents(wheel)


def check() -> None:
    built: set[str] = set()
    needed: set[str] = set()
    for wheel in sorted(DIST.glob("*.whl")):
        with zipfile.ZipFile(wheel) as archive:
            path = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
            page = email.message_from_bytes(archive.read(path))
        built.add(page["Name"])
        for line in page.get_all("Requires-Dist") or []:
            name = line.split(";")[0].split("[")[0].split(">")[0].split("=")[0].split("<")[0]
            if name.strip().startswith("skein-"):
                needed.add(name.strip())
        for file in released(page["Name"]).get(page["Version"], []):
            if file["filename"] == wheel.name and not same(file, wheel.read_bytes()):
                sys.exit(f"{wheel.name} is on PyPI with other content: raise its version")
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
    else:
        sys.exit(__doc__)
