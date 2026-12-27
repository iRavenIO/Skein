from pathlib import Path

import pytest

from skein import Skein
from skein.env.config import load_config

SERVICE = '''from skein import Driver, capability


class Contract(Driver):
    @capability(read_only=True)
    def read(self, key: str) -> int:
        """Read a key."""
        raise NotImplementedError


class Real(Contract):
    def __init__(self) -> None:
        raise RuntimeError("the real service was started")
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "service.py").write_text(SERVICE)
    (tmp_path / "answers.yaml").write_text("answers:\n  read: 42\n")
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text('[drivers.service]\nuse = "service:Real"\n')
    return tmp_path


def test_a_replaced_binding_takes_the_contract_of_its_use(root: Path) -> None:
    project = Skein(root, drivers={"service": "fake:answers.yaml"})
    assert project.problems == []
    assert project.registry.contracts["service"].capability("read") is not None
    fake = project.registry.bindings["service"]()
    assert fake.read("x") == 42


def test_a_use_that_is_no_driver_class_is_a_problem(root: Path) -> None:
    (root / "skein.toml").write_text('[drivers.service]\nuse = "service:SERVICE"\n')
    problems = Skein(root, drivers={"service": "fake:answers.yaml"}).problems
    assert any("cannot bind driver service" in problem.message for problem in problems)


def test_a_fake_written_in_the_project_needs_a_contract(root: Path) -> None:
    (root / "skein.toml").write_text('[drivers.service]\nuse = "fake:answers.yaml"\n')
    messages = [problem.message for problem in load_config(root).problems]
    assert any("a fake needs its contract class" in message for message in messages)
