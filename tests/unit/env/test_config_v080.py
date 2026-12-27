"""`[store]` and `[executors]` of 0.8.0 (docs/11, docs/16 · 2 and · 3)."""

from __future__ import annotations

from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.env.config import ProjectConfig, load_config

REMOTE = '[store]\nurl = "memory://x"\n'


def load(root: Path, text: str) -> ProjectConfig:
    (root / "skein.toml").write_text(text)
    return load_config(root)


def messages(root: Path, text: str) -> list[str]:
    found = load(root, text).problems
    assert {p.code for p in found} <= {"C002"}
    return [p.message for p in found]


def test_a_store_of_an_installed_package(tmp_path: Path) -> None:
    config = load(
        tmp_path, '[store]\nurl = "Memory://a b/c"\ncache = "/tmp/cache"\nbinding = "storage"\n'
    )
    assert not config.problems
    assert config.store_url == "Memory://a b/c"
    assert (config.store_cache, config.store_binding) == ("/tmp/cache", "storage")
    assert (ProjectConfig().store_cache, ProjectConfig().store_binding) == (".runs", None)


def test_a_missing_package_is_named(tmp_path: Path) -> None:
    [text] = messages(tmp_path, '[store]\nurl = "s3://bucket/x"\n')
    assert "no installed package offers s3:// stores" in text and "skein-stores-s3" in text


@pytest.mark.parametrize(
    ("line", "text"),
    [
        ('url = "runs"', "must be an address"),
        ('url = "file://"', "must be an address"),
        ("url = 3", "store.url: must be a string"),
        ('cache = ""', "store.cache: must name a folder"),
        ("binding = 1", "store.binding: must be a string"),
        ('ulr = "file://x"', "store.ulr: unknown setting"),
    ],
)
def test_wrong_entries_of_the_store(tmp_path: Path, line: str, text: str) -> None:
    [found] = messages(tmp_path, f"[store]\n{line}\n")
    assert text in found


@pytest.mark.parametrize(
    ("table", "store", "project"),
    [
        ("", "direct", "mounted"),
        ('project = "image"', "direct", "image"),
        ('store = "sync"', "sync", "snapshot"),
        ('store = "sync"\nproject = "image"', "sync", "image"),
        ('store = "sync"\nproject = "snapshot"', "sync", "snapshot"),
    ],
)
def test_the_pairs_that_work(tmp_path: Path, table: str, store: str, project: str) -> None:
    config = load(tmp_path, f'{REMOTE}[executors.far]\ntype = "local"\n{table}\n')
    assert not config.problems
    far = config.executors["far"]
    assert (far.store, far.project) == (store, project)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            '[executors.far]\nstore = "sync"\n',
            'executors.far.store: "sync" needs a [store] url that is no folder',
        ),
        (
            f'{REMOTE}[executors.far]\nstore = "sync"\nproject = "mounted"\n',
            'executors.far.project: "mounted" needs store = "direct"',
        ),
        (
            f'{REMOTE}[executors.far]\nproject = "snapshot"\n',
            'executors.far.project: "snapshot" needs store = "sync"',
        ),
        (
            f'{REMOTE}[executors.far]\nstore = "copy"\n',
            'executors.far.store: must be "direct" or "sync"',
        ),
        (
            f"{REMOTE}[executors.far]\nproject = 1\n",
            'executors.far.project: must be "mounted" or "image" or "snapshot"',
        ),
    ],
)
def test_the_pairs_that_cannot_work(tmp_path: Path, text: str, expected: str) -> None:
    [found] = messages(tmp_path, text)
    assert expected in found


def test_the_secrets_of_an_instance(tmp_path: Path) -> None:
    config = load(
        tmp_path,
        '[executors.local]\n[executors.local.secrets]\nAPI_KEY = "openai/key"\nB = "any text"\n',
    )
    assert not config.problems
    assert config.executors["local"].secrets == {"API_KEY": "openai/key", "B": "any text"}


@pytest.mark.parametrize(
    ("line", "text"),
    [
        ('"API-KEY" = "x"', "is no name of an environment variable"),
        ('KEY = ""', "must say where the value comes from"),
        ("KEY = 1", "executors.local.secrets.KEY: must be a string"),
    ],
)
def test_wrong_secrets_of_an_instance(tmp_path: Path, line: str, text: str) -> None:
    found = messages(tmp_path, f"[executors.local]\n[executors.local.secrets]\n{line}\n")
    assert any(text in message for message in found)


def test_what_an_executor_type_refuses_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(config: Any = None) -> Any:
        raise ValueError("this type cannot mount the project")

    monkeypatch.setattr("skein.registry.load_executors", lambda problems=None: {"local": refuse})
    load(tmp_path, "[executors.near]\ntype = 'local'\n")
    [problem] = Skein(tmp_path).problems
    assert problem.code == "R005"
    assert problem.message == "executors.near: this type cannot mount the project"


def test_an_executor_type_that_cannot_be_imported_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        name, value = "far", "far:Far"

        def load(self) -> Any:
            raise ImportError("no module named far")

    monkeypatch.setattr(
        "skein.registry.discover.entry_points",
        lambda group: [
            *entry_points(group=group),
            *([Broken()] if group == "skein.executors" else []),
        ],
    )
    load(tmp_path, "")
    [problem] = Skein(tmp_path).problems
    assert problem.code == "R007" and "'far': no module named far" in problem.message
