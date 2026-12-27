"""`extends` between driver bindings (docs/17 · One binding from another)."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.registry.settings import resolve_binding

DRIVER = '''from skein import Driver, Settings, capability, setting


class Model(Driver):
    """A model."""

    class Config(Settings):
        model: str = setting(doc="The model.")
        api_key: str = setting(secret=True, doc="The key.")
        limit: int = setting(5, doc="A limit.")

    @capability(idempotent=True)
    def ask(self, text: str) -> str:
        """Answer."""
        return f"{self.config.model} {self.config.api_key} {self.config.limit}"


class Other(Model):
    """Another."""
'''
FAST = '[drivers.fast]\nuse = "models:Model"\n'
SMART = '[drivers.smart]\nextends = "fast"\n'


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "models.py").write_text(DRIVER)
    (tmp_path / "config/drivers").mkdir(parents=True)
    (tmp_path / "config/drivers/fast.yaml").write_text("model: small\nlimit: 7\n")
    (tmp_path / "config/drivers/smart.yaml").write_text("model: large\n")
    (tmp_path / "skein.toml").write_text(FAST + SMART)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def toml_problems(root: Path, text: str) -> list[str]:
    (root / "skein.toml").write_text(text)
    return [f"{p.code} {p.message}" for p in Skein(root).problems]


def test_the_base_is_the_lowest_layer(root: Path) -> None:
    environ = {"SKEIN_DRIVERS__FAST__API_KEY": "k"}
    found = resolve_binding(Skein(root).registry, "smart", environ)
    assert found.problems == ()
    assert found.values["model"] == "large" and found.values["limit"] == 7
    assert found.secret_env == {"api_key": "SKEIN_DRIVERS__FAST__API_KEY"}
    assert found.sources["model"] == "file"
    assert found.sources["limit"] == found.sources["api_key"] == "from fast"


def test_its_own_environment_wins(root: Path) -> None:
    environ = {
        "SKEIN_DRIVERS__FAST__API_KEY": "k",
        "SKEIN_DRIVERS__SMART__API_KEY": "own",
        "SKEIN_DRIVERS__SMART__LIMIT": "9",
    }
    found = resolve_binding(Skein(root).registry, "smart", environ)
    assert found.values["limit"] == 9
    assert found.secret_env == {"api_key": "SKEIN_DRIVERS__SMART__API_KEY"}


def test_a_value_neither_has(root: Path) -> None:
    (problem,) = resolve_binding(Skein(root).registry, "smart", {}).problems
    assert problem.code == "C003" and "drivers.smart.api_key" in problem.message
    assert "SKEIN_DRIVERS__FAST__API_KEY" in (problem.hint or "")


def test_a_wrong_value_in_the_base(root: Path) -> None:
    (root / "config/drivers/fast.yaml").write_text("model: small\nlimit: many\n")
    environ = {"SKEIN_DRIVERS__FAST__API_KEY": "k"}
    (problem,) = resolve_binding(Skein(root).registry, "smart", environ).problems
    assert problem.code == "C005" and "drivers.fast.limit" in problem.message
    (root / "config/drivers/smart.yaml").write_text("model: large\nlimit: 3\n")
    assert resolve_binding(Skein(root).registry, "smart", environ).values["limit"] == 3


def test_a_base_replaced_by_a_fake_still_gives_its_settings(root: Path) -> None:
    (root / "answers.yaml").write_text("answers: {ask: hi}\n")
    sk = Skein(root, drivers={"fast": "fake:answers.yaml"})
    found = resolve_binding(sk.registry, "smart", {"SKEIN_DRIVERS__FAST__API_KEY": "k"})
    assert found.problems == () and found.values["limit"] == 7


def test_problems(root: Path) -> None:
    more = '[drivers.best]\nextends = "smart"\n'
    (chain,) = toml_problems(root, FAST + SMART + more)
    assert chain.startswith("C002 drivers.best.extends") and "itself extends 'fast'" in chain
    loop = toml_problems(root, '[drivers.a]\nextends = "b"\n[drivers.b]\nextends = "a"\n')
    assert len(loop) == 2 and all("itself extends" in problem for problem in loop)
    (own,) = toml_problems(root, '[drivers.a]\nextends = "a"\n')
    assert "itself" in own
    (unknown,) = toml_problems(root, FAST + '[drivers.smart]\nextends = "slow"\n')
    assert "unknown driver binding 'slow'" in unknown
    (use,) = toml_problems(root, FAST + SMART + 'use = "models:Other"\n')
    assert "models:Other" in use and "models:Model" in use
    assert toml_problems(root, FAST + SMART + 'use = "models:Model"\n') == []


def test_config_names_the_source(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SKEIN_DRIVERS__FAST__API_KEY", "hush-hush")
    assert main(["config", "smart"]) == 0
    out = capsys.readouterr().out
    assert "drivers.smart.model = large (file)" in out
    assert "drivers.smart.limit = 7 (from fast)" in out
    assert "drivers.smart.api_key = *** (from fast)" in out and "hush" not in out
