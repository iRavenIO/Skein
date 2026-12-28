"""Store plugins and their settings (docs/18 · Store packages)."""

import os
import traceback
import warnings
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.registry.stores import store_access
from skein.sdk import RemoteRoot, RemoteStore, StoreError
from skein.sdk.stores import GROUP, load_store

DRIVER = '''from skein import Driver, Settings, capability, setting


class Files(Driver):
    """Objects."""

    class Config(Settings):
        endpoint: str = setting("http://a", doc="Where.")
        key: str = setting(secret=True, doc="The key.")

    @capability(read_only=True)
    def read(self, path: str) -> str:
        """Read."""
'''


class Root:
    conditional = True

    def get(self, key: str) -> bytes:
        raise KeyError(key)

    def put(self, key: str, data: bytes, *, if_absent: bool = False) -> bool:
        return True

    def list(self, prefix: str) -> list[str]:
        return []

    def delete(self, key: str) -> None: ...
    def download(self, key: str, to: Path) -> None: ...
    def upload(self, path: Path, key: str) -> None: ...


class Store:
    scheme = "box"
    opened: list[tuple[str, dict[str, Any]]] = []

    def open(self, url: str, settings: Mapping[str, Any]) -> RemoteRoot:
        self.opened.append((url, dict(settings)))
        if settings.get("endpoint") == "http://down":
            raise RuntimeError("no route")
        return Root()


def register(monkeypatch: pytest.MonkeyPatch, *plugins: Any, name: str = "box") -> None:
    def loader(plugin: Any) -> Any:
        def load() -> Any:
            if isinstance(plugin, Exception):
                raise plugin
            return plugin

        return load

    entries = [
        SimpleNamespace(name=name, dist=SimpleNamespace(name=f"package-{i}"), load=loader(p))
        for i, p in enumerate(plugins)
    ]
    monkeypatch.setattr(
        "skein.sdk.stores.entry_points", lambda group: entries if group == GROUP else []
    )
    Store.opened = []


def project(tmp_path: Path, store: str, drivers: str = "") -> Skein:
    (tmp_path / "objects.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text(f"[store]\n{store}\n{drivers}")
    return Skein(tmp_path)


def test_a_class_and_an_object_are_plugins(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(Store(), RemoteStore) and isinstance(Root(), RemoteRoot)
    for given in (Store, Store()):
        register(monkeypatch, given)
        plugin, reason = load_store("box")
        assert isinstance(plugin, Store) and reason == ""


def test_no_plugin_is_a_reason_without_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    register(monkeypatch)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert load_store("box") == (None, "no installed package offers it")


@pytest.mark.parametrize(
    ("plugins", "reason"),
    [
        ((Store, Store), "two or more packages register it: package-0, package-1"),
        ((ImportError("no boto"),), "package-0: ImportError: no boto"),
        ((object,), "package-0: it has no scheme and open"),
    ],
)
def test_a_plugin_that_cannot_be_used_gives_a_warning(
    monkeypatch: pytest.MonkeyPatch, plugins: tuple[Any, ...], reason: str
) -> None:
    register(monkeypatch, *plugins)
    with pytest.warns(UserWarning, match="store plugin 'box' is not used"):
        assert load_store("box") == (None, reason)


def test_file_is_no_plugin() -> None:
    from importlib.metadata import entry_points

    assert not [entry for entry in entry_points(group=GROUP) if entry.name == "file"]


def test_the_settings_are_those_of_the_named_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    register(monkeypatch, Store)
    sk = project(tmp_path, 'binding = "mine"', '[drivers.mine]\nuse = "objects:Files"')
    (tmp_path / "config/drivers").mkdir(parents=True)
    (tmp_path / "config/drivers/mine.yaml").write_text("endpoint: http://b\n")
    environ = {"SKEIN_DRIVERS__MINE__KEY": "k-1"}
    access = store_access(sk.registry, environ, url="box://bucket/prefix")
    assert access.problems == ()
    assert access.settings["endpoint"] == "http://b" and "key" not in access.settings
    assert access.secret_env == {"key": "SKEIN_DRIVERS__MINE__KEY"}
    assert access.secrets(environ) == ["k-1"]
    access.open(environ)
    ((url, settings),) = Store.opened
    assert url == "box://bucket/prefix"
    assert settings["endpoint"] == "http://b" and settings["key"] == "k-1"


def test_without_a_name_the_binding_of_the_scheme_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    register(monkeypatch, Store)
    sk = project(tmp_path, "", '[drivers.box]\nuse = "objects:Files"')
    access = store_access(sk.registry, {"SKEIN_DRIVERS__BOX__KEY": "k"}, url="box://b")
    assert access.settings["endpoint"] == "http://a"
    assert store_access(sk.registry, {}, url="other://b").settings == {}


def test_problems_of_the_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(monkeypatch, Store)
    sk = project(tmp_path, "", '[drivers.box]\nuse = "objects:Files"')
    (problem,) = store_access(sk.registry, {}, url="box://b").problems
    assert problem.code == "C003" and "drivers.box.key" in problem.message
    sk = project(tmp_path, 'binding = "gone"')
    (problem,) = store_access(sk.registry, {}, url="box://b").problems
    assert problem.code == "C002" and "'gone'" in problem.message


def test_a_store_that_cannot_be_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(monkeypatch, Store)
    sk = project(tmp_path, "", '[drivers.box]\nuse = "objects:Files"')
    environ = {"SKEIN_DRIVERS__BOX__KEY": "k", "SKEIN_DRIVERS__BOX__ENDPOINT": "http://down"}
    with pytest.raises(StoreError, match="box://b cannot be opened: RuntimeError: no route"):
        store_access(sk.registry, environ, url="box://b").open(environ)
    with pytest.raises(StoreError, match="no installed package offers it"):
        store_access(sk.registry, environ, url="nope://b").open(environ)


KEPT = DRIVER.replace(
    '''    """Objects."""
''',
    '''    """Objects."""

    env = ["BOX_KEY:secret", "BOX_REGION"]
''',
)


@pytest.mark.parametrize("variable", ["BOX_KEY", "OTHER_KEY"])
def test_an_error_of_the_store_has_no_secret_variable_of_its_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    class Telling(Store):
        def open(self, url: str, settings: Mapping[str, Any]) -> RemoteRoot:
            raise RuntimeError(f"refused {os.environ[variable]} in made-up-region")

    register(monkeypatch, Telling)
    moved = "" if variable == "BOX_KEY" else 'env = { BOX_KEY = "OTHER_KEY" }\n'
    (tmp_path / "kept.py").write_text(KEPT)
    (tmp_path / "skein.toml").write_text(
        '[store]\nurl = "box://bucket"\n[drivers.box]\nuse = "kept:Files"\n' + moved
    )
    monkeypatch.setenv("SKEIN_DRIVERS__BOX__KEY", "made-up-setting-12")
    monkeypatch.setenv("BOX_REGION", "made-up-region")
    monkeypatch.setenv(variable, "made-up-value-77")
    sk = Skein(tmp_path)
    [problem] = sk.store_problems()
    assert "refused *** in made-up-region" in problem.message
    assert "made-up-value-77" not in str(sk.store_error(StoreError("got made-up-value-77")))


class Refusing(Root):
    """A store that opens, and then refuses every request with a text that holds secrets."""

    def _refuse(self, *args: Any, **kwargs: Any) -> Any:
        said = f"refused {os.environ['BOX_KEY']} and {os.environ['SKEIN_DRIVERS__BOX__KEY']}"
        raise StoreError(said)

    get = put = list = delete = download = upload = _refuse


def refusing_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    class Opens(Store):
        def open(self, url: str, settings: Mapping[str, Any]) -> RemoteRoot:
            return Refusing()

    register(monkeypatch, Opens)
    (tmp_path / "kept.py").write_text(KEPT)
    (tmp_path / "skein.toml").write_text(
        '[store]\nurl = "box://bucket"\n[drivers.box]\nuse = "kept:Files"\n'
    )
    monkeypatch.setenv("SKEIN_DRIVERS__BOX__KEY", "made-up-setting-12")
    monkeypatch.setenv("BOX_KEY", "made-up-value-77")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    "command",
    ["once list", "once done abcdef", "once forget abcdef", "once forget abcdef --yes", "runs"],
)
def test_a_request_that_the_store_refuses_is_a_short_masked_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    refusing_project(tmp_path, monkeypatch)
    assert main(command.split()) == 2
    said = "".join(capsys.readouterr())
    assert "the run store box://bucket cannot be read: refused *** and ***" in said
    assert "made-up" not in said and "Traceback" not in said


def test_the_records_of_once_raise_the_masked_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sk = Skein(refusing_project(tmp_path, monkeypatch))
    calls: tuple[Callable[[], object], ...] = (
        sk.once_records,
        lambda: sk.forget_once("abcdef"),
        lambda: sk.done_once("abcdef"),
        lambda: sk.once_of_others("abcdef"),
    )
    for call in calls:
        with pytest.raises(ValueError, match="cannot be read") as raised:
            call()
        assert "made-up" not in "".join(traceback.format_exception(raised.value))
