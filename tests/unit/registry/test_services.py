"""T20.1: `[services.<name>]` and the `Service` protocol."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.env.config import load_config
from skein.registry import Registry
from skein.registry.services import resolve_service
from skein.sdk.services import Service, make_service
from skein.sdk.settings import NoValue

CODE = '''
"""Services for the tests."""

from typing import Any

from skein.sdk.settings import Settings, setting


class Forecaster:
    """Answers forecasts."""

    class Config(Settings):
        model: str = setting(doc="The model it loads.")
        port: int = setting(8123, doc="Where it listens.")
        key: str = setting(secret=True, doc="The key of the model's owner.")

    contract = "forecast"

    @property
    def port(self) -> int:
        return self.config.port

    @property
    def owner(self) -> str:
        return self.config.key

    def serve(self) -> None: ...

    def ready(self) -> bool:
        return True

    def binding(self, address: str) -> dict[str, Any]:
        return {"use": "x:Y", "settings": {"base_url": f"http://{address}"}}


class Plain:
    contract, port = "forecast", 9

    def serve(self) -> None: ...

    def ready(self) -> bool:
        return True

    def binding(self, address: str) -> dict[str, Any]:
        return {}


class NoReady:
    def serve(self) -> None: ...

    def binding(self, address: str) -> dict[str, Any]:
        return {}


class OddConfig(Plain):
    Config = dict


thing = Plain()
'''
TABLE = '[services.oracle]\nuse = "served:Forecaster"\nmodel = "small"\n'


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "served.py").write_text(CODE)
    (tmp_path / "flows").mkdir()
    for name in ("SKEIN_SERVICES__ORACLE__MODEL", "SKEIN_SERVICES__ORACLE__KEY"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def registry(root: Path, toml: str) -> Registry:
    (root / "skein.toml").write_text(toml)
    return Registry(load_config(root), root)


def messages(found: Registry) -> list[str]:
    return [f"{problem.code} {problem.message}" for problem in found.problems]


def test_a_service_has_its_class_its_tags_and_its_timeout(root: Path) -> None:
    found = registry(root, TABLE + 'requires = ["gpu"]\nready_timeout = "5 min"\n')
    assert messages(found) == []
    service = found.services["oracle"]
    assert service.cls.__name__ == "Forecaster"
    assert (service.table.requires, service.table.ready_timeout_s) == (("gpu",), 300)
    assert service.table.settings == {"model": "small"}
    assert [item.name for item in service.settings] == ["model", "port", "key"]


def test_the_defaults_of_a_table(root: Path) -> None:
    table = registry(root, '[services.plain]\nuse = "served:Plain"\n').services["plain"].table
    assert (table.requires, table.ready_timeout_s, table.settings) == ((), 120, {})


def test_the_layers_of_its_settings(root: Path) -> None:
    found = registry(root, TABLE + "port = 1\n")
    environ = {"SKEIN_SERVICES__ORACLE__KEY": "k"}
    resolved = resolve_service(found, "oracle", environ)
    assert resolved.values == {"model": "small", "port": 1}
    assert resolved.secret_env == {"key": "SKEIN_SERVICES__ORACLE__KEY"}
    assert resolved.sources["model"] == "from skein.toml"
    assert resolved.problems == ()
    environ["SKEIN_SERVICES__ORACLE__MODEL"] = "middle"
    assert resolve_service(found, "oracle", environ).values["model"] == "middle"
    (root / "config/services").mkdir(parents=True)
    (root / "config/services/oracle.yaml").write_text("model: large\n")
    assert resolve_service(found, "oracle", environ).values["model"] == "large"


@pytest.mark.parametrize(
    ("more", "expected"),
    [
        ("colour = 1\n", ("C006", "services.oracle.colour")),
        ('port = "high"\n', ("C005", "services.oracle.port")),
        ('key = "abc"\n', ("C004", "services.oracle.key is a secret")),
        ("", ("C003", "services.oracle.key is required")),
    ],
)
def test_what_is_wrong_with_its_settings(root: Path, more: str, expected: tuple[str, str]) -> None:
    problems = resolve_service(registry(root, TABLE + more), "oracle", {}).problems
    assert any(p.code == expected[0] and expected[1] in p.message for p in problems)
    assert "abc" not in str(problems)


@pytest.mark.parametrize(
    ("toml", "expected"),
    [
        ('[services.log]\nuse = "a:B"\n', "services.log: log is a service of the core"),
        ('[services.tracing]\nuse = "a:B"\n', "services.tracing: tracing is a service"),
        ('[services.x]\nuse = "word"\n', "services.x.use: must name a class"),
        ("[services.x]\nport = 1\n", "services.x.use: must name a class"),
        ('[services.a-b]\nuse = "a:B"\n', "services.a-b: a flow writes the name"),
        ('[services.x]\nuse = "served:Plain"\nrequires = "gpu"\n', "services.x.requires"),
        ('[services.x]\nuse = "served:Plain"\nready_timeout = 3\n', "services.x.ready_timeout"),
        ("services = 3\n", "services: must be a table"),
        (
            '[drivers.x]\nuse = "served:D"\n[services.x]\nuse = "served:Plain"\n',
            "services.x: [drivers.x] has the same name",
        ),
    ],
)
def test_a_table_that_is_wrong(root: Path, toml: str, expected: str) -> None:
    assert any(m.startswith("C002") and expected in m for m in messages(registry(root, toml)))


@pytest.mark.parametrize(
    ("use", "expected"),
    [
        ("served:NoReady", "it has no ready()"),
        ("served:thing", "is not a class"),
        ("served:Absent", "Absent"),
        ("nowhere:Thing", "nowhere"),
        ("served:OddConfig", "Config is not a Settings class"),
    ],
)
def test_a_class_that_is_no_service(root: Path, use: str, expected: str) -> None:
    found = registry(root, f'[services.x]\nuse = "{use}"\n')
    assert found.services == {}
    assert any("cannot use service x" in m and expected in m for m in messages(found))


def test_a_service_is_made_with_its_settings(root: Path) -> None:
    cls = registry(root, TABLE).services["oracle"].cls
    service: Service = make_service(cls, {"model": "small", "port": 7}, {"key": "k"})
    assert (service.contract, service.port) == ("forecast", 7)
    assert service.config.key == "k"  # type: ignore[attr-defined]
    without = make_service(cls, {"model": "small", "port": 7}, without=["key"])
    assert without.port == 7
    with pytest.raises(NoValue):
        _ = without.owner  # type: ignore[attr-defined]
    plain = registry(root, '[services.p]\nuse = "served:Plain"\n').services["p"].cls
    assert make_service(plain, {}).port == 9


def test_config_lists_the_services(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    registry(root, TABLE + 'requires = ["gpu"]\n')
    report = Skein(root).config_report("services.oracle")
    values = {entry.address: (entry.value, entry.source) for entry in report.entries}
    assert values == {
        "services.oracle.use": ("served:Forecaster", "from skein.toml"),
        "services.oracle.requires": (["gpu"], "from skein.toml"),
        "services.oracle.ready_timeout": (120.0, "default"),
        "services.oracle.model": ("small", "from skein.toml"),
        "services.oracle.port": (8123, "default"),
        "services.oracle.key": (None, "missing"),
    }
    assert [problem.code for problem in report.problems] == ["C003"]
    everything = {entry.address for entry in Skein(root).config_report().entries}
    assert {*values, "services.log.level"} <= everything
    with pytest.raises(ValueError, match=r"known: services\.oracle, services\.log"):
        Skein(root).config_report("services.other")
    monkeypatch.chdir(root)
    main(["config", "services.oracle", "--json"])

    assert "served:Forecaster" in json.dumps(json.loads(capsys.readouterr().out))


def test_a_secret_of_a_service_is_one_of_the_project(root: Path) -> None:
    from skein.api.placing import secret_names_of

    registry(root, TABLE)
    assert secret_names_of(Skein(root)) == ["SKEIN_SERVICES__ORACLE__KEY"]
