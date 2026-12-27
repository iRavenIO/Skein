import hashlib
import importlib
import json
import sys
from collections.abc import Iterator
from importlib import metadata
from pathlib import Path

import pytest

import skein
from skein.builtin.rows import IndexRows
from skein.sdk.loading import load_file
from skein.sdk.step import Step
from skein.worker import identity
from skein.worker.identity import code_identity

STEP = '''from skein import then
{imports}

@then("do it")
def do(ctx):
    """Do it."""
'''


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A folder of installed packages, outside the project."""
    folder = tmp_path / "env/site-packages"
    folder.mkdir(parents=True)
    monkeypatch.syspath_prepend(str(folder))
    identity._distribution.cache_clear()
    yield folder
    identity._distribution.cache_clear()
    for name in [n for n in sys.modules if n.startswith("acme_")]:
        del sys.modules[name]


def install(site: Path, name: str, version: str, url: str | None = None) -> None:
    info = site / f"{name}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    (info / "RECORD").write_text("" if url else f"{name}/__init__.py,,\n{name}/work.py,,\n")
    if url is not None:
        data = {"url": url, "dir_info": {"editable": True}}
        (info / "direct_url.json").write_text(json.dumps(data))


def package(folder: Path, name: str) -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "__init__.py").write_text("")
    (folder / name / "work.py").write_text(STEP.format(imports=""))


def step_of(module: str) -> type[Step]:
    found: type[Step] = importlib.import_module(module).do
    return found


def test_a_package_step(site: Path, tmp_path: Path) -> None:
    package(site, "acme_steps")
    install(site, "acme_steps", "1.2.0")
    assert code_identity(step_of("acme_steps.work"), tmp_path / "project") == {
        "dist": "acme_steps",
        "version": "1.2.0",
    }


def test_an_editable_package_step(
    site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "my source"
    package(source / "src", "acme_edit")
    install(site, "acme_edit", "0.1", (tmp_path / "my source").as_uri())
    monkeypatch.syspath_prepend(str(source / "src"))
    found = code_identity(step_of("acme_edit.work"), tmp_path / "project")
    assert (found["dist"], found["version"]) == ("acme_edit", "0.1")
    assert sorted(found["files"]) == ["acme_edit/__init__.py", "acme_edit/work.py"]


def test_a_built_in_step(tmp_path: Path) -> None:
    assert code_identity(IndexRows, tmp_path) == {"skein": metadata.version("skein-core")}
    assert skein.__version__ == metadata.version("skein-core")


def test_a_project_step_has_every_project_file_it_imports(tmp_path: Path) -> None:
    files = {
        "steps/a.py": STEP.format(
            imports="import json\nfrom steps import _b\nfrom lib.deep.c import X\n"
        ),
        "steps/_b.py": "def f():\n    from steps._d import Y\n    return Y\n",
        "steps/_d.py": "Y = 1\n",
        "steps/other.py": "",
        "lib/__init__.py": "",
        "lib/deep/__init__.py": "",
        "lib/deep/c.py": "from . import e\nfrom ..f import Z\nX = e\n",
        "lib/deep/e.py": "from steps import _b\n",
        "lib/f.py": "Z = 1\n",
        "lib/unused.py": "",
        ".venv/lib/site-packages/json/__init__.py": "",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    (cls,), problems = load_file(tmp_path / "steps/a.py", tmp_path)
    assert not problems
    found = code_identity(cls, tmp_path)["files"]
    assert next(iter(found)) == "steps/a.py"
    assert sorted(found) == [
        "lib/__init__.py",
        "lib/deep/__init__.py",
        "lib/deep/c.py",
        "lib/deep/e.py",
        "lib/f.py",
        "steps/_b.py",
        "steps/_d.py",
        "steps/a.py",
    ]
    assert found["steps/_d.py"] == hashlib.sha256(b"Y = 1\n").hexdigest()
