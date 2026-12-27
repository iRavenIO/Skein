"""Schemas a step declares are checked before a run (docs/05 · Schemas)."""

from pathlib import Path
from typing import Any

import pytest

from skein import Skein, then
from skein.cli import main
from skein.sdk.loading import load_symbol
from skein.testing import fake

MODEL = '''from typing import Any

from skein import Driver, capability
from skein.sdk import DriverError


class Model(Driver):
    """A model."""

    def precheck(self, capability, params):
        if "format" in str(params.get("schema")):
            raise DriverError("the keyword 'format' is not supported", kind="invalid_request")

    @capability(idempotent=True, answer_schema="schema")
    def structured(self, prompt: str, schema: dict[str, Any], name: str = "") -> dict[str, Any]:
        """Answer."""
        raise NotImplementedError


class Strict(Model):
    """A provider with a limit of its own; it cannot be built without a key."""

    def __init__(self, key):
        raise AssertionError("not built at plan time")

    def precheck(self, capability, params):
        super().precheck(capability, params)
        if len(params["schema"].get("properties", {})) > 1:
            raise DriverError("at most 1 property", kind="invalid_request")

    def structured(self, prompt, schema, name=""):
        return {}
'''
STEPS = '''from skein import Result, Then

SCHEMA = {"type": "object", "properties": PROPERTIES}


class Judge(Then):
    """Judge."""

    pattern = "judge it"
    drivers = {"model": ["structured"]}
    DECLARED

    def run(self, ctx):
        ctx.drivers.model.structured("Judge.", SCHEMA, name="judgement")
        return Result(0)
'''
EMAIL = '{"mail": {"type": "string", "format": "email"}}'
FINE = '{"mail": {"type": "string"}}'
TWO = '{"a": {"type": "string"}, "b": {"type": "string"}}'
FAKE = 'use = "fake:answers.yaml"\ncontract = "models:Model"\n'


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "models.py").write_text(MODEL)
    (tmp_path / "answers.yaml").write_text("answers:\n  structured: {mail: a}\n")
    (tmp_path / "flows/f.skein").write_text("FLOW: F\n  THEN judge it\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def project(root: Path, properties: str, declared: bool = True, driver: str = FAKE) -> None:
    text = STEPS.replace("PROPERTIES", properties)
    text = text.replace("DECLARED", 'schemas = {"judgement": SCHEMA}' if declared else "")
    (root / "steps/judge.py").write_text(text)
    (root / "skein.toml").write_text(f"[drivers.model]\n{driver}")


def test_row_97_a_schema_the_driver_refuses(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project(root, EMAIL)
    assert main(["check"]) == 2
    out = "".join(capsys.readouterr())
    assert "'judge'" in out and "'judgement'" in out
    assert "the keyword 'format' is not supported" in out and "f.skein:2" in out
    assert main(["run", "flows/f.skein"]) == 2
    assert not (root / ".runs").exists() or not list((root / ".runs").glob("*/steps/*"))


def test_an_undeclared_schema_is_a_warning(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    project(root, EMAIL, declared=False)
    assert main(["check"]) == 0
    printed = capsys.readouterr()
    assert "declares no schemas" in printed.err and "judge.py:14" in printed.err
    assert main(["plan", "flows/f.skein"]) == 0
    assert "declares no schemas" in capsys.readouterr().err
    assert [p.code for p in Skein(root).check_all()[1]] == ["R010"]


def test_a_good_schema(root: Path) -> None:
    project(root, FINE)
    sk = Skein(root)
    planned = sk.plan("flows/f.skein")
    assert planned.problems == () and planned.warnings == ()
    run = sk.run("flows/f.skein")
    assert run.status == "passed", run.explain()


@pytest.mark.parametrize("driver", ['use = "models:Strict"\n', FAKE.replace("Model", "Strict")])
def test_the_limits_of_the_bound_class(root: Path, driver: str) -> None:
    project(root, TWO, driver=driver)
    (problem,) = Skein(root).plan("flows/f.skein").problems
    assert problem.code == "P039" and "at most 1 property" in problem.message
    project(root, TWO)
    assert Skein(root).plan("flows/f.skein").problems == ()


def test_a_driver_object_is_checked_by_its_class(root: Path) -> None:
    project(root, FINE)
    contract: Any = load_symbol("models:Model", root)
    model = fake(contract, answers={"structured": {"mail": "a"}})
    run = Skein(root).run("flows/f.skein", driver_objects={"model": model})
    assert run.status == "passed", run.explain()
    project(root, EMAIL)
    refused = Skein(root).run("flows/f.skein", driver_objects={"model": model})
    assert [p.code for p in refused.problems] == ["P039"]


def test_a_function_step_and_a_wrong_declaration() -> None:
    @then("judge", schemas={"a": {"type": "object"}})
    def judge(ctx):  # type: ignore[no-untyped-def]
        """Judge."""

    assert judge.to_def().schemas == {"a": {"type": "object"}}

    @then("judge", schemas={"a": "object"})
    def wrong(ctx):  # type: ignore[no-untyped-def]
        """Judge."""

    with pytest.raises(TypeError, match="schemas"):
        wrong.to_def()
