"""T20.2: `SERVE` in the plan, and `WITH` with a service."""

from pathlib import Path

import pytest

from skein import Skein
from skein.api.placing import beside_engine_at
from skein.api.results import PlanResult
from skein.cli import main
from skein.model.plan import plan_hash
from skein.model.serialize import from_json, to_json
from skein.testing import plan_flow
from tests.support.v021 import project, write

MODULE = '''
"""A driver contract and a service for it."""

from typing import Any

from skein import Driver, capability
from skein.sdk.settings import Settings, setting


class Oracle(Driver):
    """Answers questions."""

    env = ["ORACLE_KEY:secret"]

    @capability(read_only=True)
    def ask(self, question: str) -> str: ...


class LocalOracle(Oracle):
    def ask(self, question: str) -> str:
        return question.upper()


class Other(Driver):
    @capability(read_only=True)
    def look(self) -> str: ...


class LocalOther(Other):
    def look(self) -> str:
        return ""


class Server:
    class Config(Settings):
        contract: str = setting("served:Oracle")
        key: str = setting(secret=True)

    port = 9

    @property
    def contract(self) -> str:
        return self.config.contract

    def serve(self) -> None: ...

    def ready(self) -> bool:
        return True

    def binding(self, address: str) -> dict[str, Any]:
        return {"use": "served:LocalOracle", "settings": {}}


class Plain(Server):
    Config = None
    contract = "served:Oracle"


class Secretive(Server):
    @property
    def contract(self) -> str:
        return self.config.key
'''
STEP = '''
from skein import Result, then


@then("ask {question}", drivers={"oracle": ["ask"]}, outputs={"answer": str})
def ask(ctx, question):
    """Ask the oracle."""
    return Result(0, outputs={"answer": ctx.drivers.oracle.ask(question)})
'''
SERVER = '[services.small]\nuse = "served:Server"\n'
PLACES = """
[executors]
order = ["here", "gpu"]
[executors.here]
type = "local"
[executors.gpu]
type = "local"
offers = ["gpu"]
options = {{ memory = "1Gi" }}
[executors.gpu.tags.gpu]
cards = 1
{more}
"""
SERVED = "  BACKGROUND:\n    SERVE the small model [small]\n"
ASK = "  THEN ask why\n    WITH [small]\n"


@pytest.fixture(autouse=True)
def key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKEIN_SERVICES__SMALL__KEY", "k")
    monkeypatch.delenv("ORACLE_KEY", raising=False)


def planned(tmp_path: Path, body: str, config: str = SERVER, **options: object) -> PlanResult:
    root = project(tmp_path, STEP, config)
    (root / "served.py").write_text(MODULE)
    return Skein(root, **options).plan(write(root, body))  # type: ignore[arg-type]


def problems(result: PlanResult) -> list[str]:
    return [f"{p.code} {p.message}" for p in result.problems]


def test_a_line_uses_a_service_of_the_flow(tmp_path: Path) -> None:
    result = planned(tmp_path, SERVED + ASK)
    assert problems(result) == [] and result.warnings == ()
    assert result.plan is not None
    (service,) = result.plan.services
    assert (service.name, service.use, service.contract) == (
        "small",
        "served:Server",
        "served:Oracle",
    )
    assert (service.executor, service.tags, service.ready_timeout_s) == ("local", (), 120)
    assert service.location.line == 3
    assert result.lines[0].drivers == {"oracle": "small"}
    data = to_json(result.plan)
    assert from_json(type(result.plan), data) == result.plan


def test_a_plan_without_services_has_the_form_it_had(tmp_path: Path) -> None:
    result = planned(tmp_path, "  THEN work one\n")
    assert result.plan is not None and "services" not in to_json(result.plan)


def test_an_unknown_service(tmp_path: Path) -> None:
    result = planned(tmp_path, "  BACKGROUND:\n    SERVE a model [smal]\n  THEN work one\n")
    assert problems(result) == ["P053 no service is named smal in skein.toml"]
    assert result.problems[0].hint == "Did you mean [small]?"
    assert result.problems[0].location is not None and result.problems[0].location.line == 3


def test_a_line_with_a_service_that_background_does_not_serve(tmp_path: Path) -> None:
    result = planned(tmp_path, ASK)
    assert problems(result) == ["P054 small is a service, and BACKGROUND does not serve it"]
    assert result.problems[0].hint == "Write in BACKGROUND: SERVE [small]"


def test_the_hint_can_be_written_as_it_is(tmp_path: Path) -> None:
    result = planned(tmp_path, "  BACKGROUND:\n    SERVE [small]\n" + ASK)
    assert problems(result) == []


def test_the_contract_decides_as_for_a_binding(tmp_path: Path) -> None:
    more = '[drivers.oracle]\nuse = "served:LocalOther"\n'
    result = planned(tmp_path, SERVED + ASK, SERVER + more)
    assert any(text.startswith("P045 small is a Oracle") for text in problems(result))


def test_a_contract_by_the_name_of_a_binding(tmp_path: Path) -> None:
    config = SERVER + 'contract = "oracle"\n[drivers.oracle]\nuse = "served:LocalOracle"\n'
    assert problems(planned(tmp_path, SERVED + ASK, config)) == []


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (SERVER + 'contract = "forecast"\n', "no installed driver package offers 'forecast'"),
        ('[services.small]\nuse = "served:Secretive"\n', "cannot tell which contract"),
        (SERVER + 'contract = "served:Server"\n', "cannot tell which contract"),
    ],
)
def test_a_contract_that_cannot_be_told(tmp_path: Path, config: str, expected: str) -> None:
    found = problems(planned(tmp_path, SERVED + "  THEN work one\n", config))
    assert len(found) == 1 and found[0].startswith("P055") and expected in found[0]


def test_wrong_settings_of_a_service_are_problems_of_the_plan(tmp_path: Path) -> None:
    found = problems(planned(tmp_path, SERVED + ASK, SERVER + "colour = 1\n"))
    assert found == ["C006 services.small.colour is not a setting of this services.small"]


def test_a_service_nobody_serves_is_not_looked_at(tmp_path: Path) -> None:
    assert problems(planned(tmp_path, "  THEN work one\n", SERVER + "colour = 1\n")) == []


def test_a_secret_without_a_value_is_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SKEIN_SERVICES__SMALL__KEY")
    result = planned(tmp_path, SERVED + ASK)
    assert problems(result) == []
    assert [p.code for p in result.warnings] == ["C003"]
    run = Skein(tmp_path).run(tmp_path / "flows/test.skein")
    assert run.exit_status == 2 and [p.code for p in run.problems] == ["C003"]


def test_the_tags_of_a_service_place_it(tmp_path: Path) -> None:
    config = PLACES.format(more=SERVER + 'requires = ["gpu"]')
    result = planned(tmp_path, SERVED + ASK, config)
    assert problems(result) == [] and result.plan is not None
    (service,) = result.plan.services
    assert (service.executor, service.tags) == ("gpu", ("gpu",))
    assert service.settings == {"memory": "1Gi", "cards": 1}
    assert service.not_enforced == ("gpu",)
    assert result.lines[0].executor == "here"


def test_a_service_has_the_tags_of_the_project_but_not_of_the_flow(tmp_path: Path) -> None:
    config = PLACES.format(more='[needs]\ndefault = ["gpu"]\n' + SERVER)
    result = planned(tmp_path, SERVED + ASK, config)
    assert result.plan is not None and result.plan.services[0].executor == "gpu"
    body = "  REQUIRES [gpu]\n" + SERVED + ASK
    result = planned(tmp_path, body, PLACES.format(more=SERVER))
    assert problems(result) == [] and result.plan is not None
    assert (result.plan.services[0].executor, result.lines[0].executor) == ("here", "gpu")


def test_a_tag_that_nobody_offers(tmp_path: Path) -> None:
    result = planned(tmp_path, SERVED + ASK, SERVER + 'requires = ["moon"]\n')
    assert problems(result) == ["P018 no executor instance offers moon"]
    assert result.problems[0].location is not None and result.problems[0].location.line == 3


def test_where_a_service_runs_is_part_of_the_plan(tmp_path: Path) -> None:
    here = planned(tmp_path, SERVED + ASK, PLACES.format(more=SERVER)).plan
    there = planned(tmp_path, SERVED + ASK, PLACES.format(more=SERVER + 'requires = ["gpu"]')).plan
    assert here is not None and there is not None and here.hash != there.hash
    moved = beside_engine_at(here, "gpu")
    assert moved.services[0].executor == "gpu:engine" and moved.hash == plan_hash(here)


def test_a_dry_run_needs_outputs_for_a_line_with_a_service(tmp_path: Path) -> None:
    planned(tmp_path, SERVED + ASK)
    run = Skein(tmp_path).run(tmp_path / "flows/test.skein", dry_run=True)
    assert [problem.code for problem in run.problems] == ["P028"]


def test_a_driver_in_place_of_a_service(tmp_path: Path) -> None:
    result = planned(tmp_path, SERVED + ASK, drivers={"small": "served:LocalOracle"})
    assert [text for text in problems(result) if not text.startswith("P017")] == []
    assert result.plan is not None and result.plan.services == ()
    (tmp_path / "answers.yaml").write_text("ask: because\n")
    result = planned(
        tmp_path,
        SERVED + ASK,
        '[services.small]\nuse = "served:Plain"\n',
        drivers={"small": "fake:answers.yaml"},
    )
    assert [text for text in problems(result) if not text.startswith("P017")] == []
    assert result.plan is not None and result.plan.services == ()


FAKE = {"small": "fake:answers.yaml"}


def faked(tmp_path: Path, config: str, **more: object) -> list[str]:
    """The problems of the plan with a fake in place of the service, without those of `env`."""
    (tmp_path / "answers.yaml").write_text("answers: {}\n")
    result = planned(tmp_path, SERVED + ASK, config, drivers=FAKE, **more)
    assert result.plan is None or result.plan.services == ()
    return [text for text in problems(result) if not text.startswith("P017")]


def test_a_fake_for_a_service_whose_contract_follows_from_its_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R25: from the default, `skein.toml`, the environment, the YAML file and `settings=`."""
    other = SERVER + 'contract = "served:Other"\n'
    assert faked(tmp_path, SERVER) == []
    assert any(t.startswith("P045 small is a Other") for t in faked(tmp_path, other))
    monkeypatch.setenv("SKEIN_SERVICES__SMALL__CONTRACT", "served:Oracle")
    assert faked(tmp_path, other) == []
    (tmp_path / "config/services").mkdir(parents=True)
    (tmp_path / "config/services/small.yaml").write_text("contract: served:Other\n")
    assert any(t.startswith("P045 small is a Other") for t in faked(tmp_path, SERVER))
    assert faked(tmp_path, SERVER, settings={"services.small.contract": "served:Oracle"}) == []


def test_a_fake_for_a_service_needs_no_secret_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SKEIN_SERVICES__SMALL__KEY")
    assert faked(tmp_path, SERVER) == []


def test_a_fake_for_a_service_with_the_contract_of_a_binding(tmp_path: Path) -> None:
    """By its name, as in the plan without the fake."""
    config = SERVER + 'contract = "oracle"\n[drivers.oracle]\nuse = "served:LocalOracle"\n'
    assert faked(tmp_path, config) == []


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ('[services.small]\nuse = "served:Secretive"\n', "it follows from the secret setting key"),
        (SERVER + "contract = 1\n", "services.small.contract: 1 is not a str"),
        (SERVER + 'contract = "forecast"\n', "no installed driver package offers 'forecast'"),
    ],
)
def test_a_fake_for_a_service_whose_contract_cannot_be_told(
    tmp_path: Path, config: str, expected: str
) -> None:
    with pytest.raises(ValueError, match="--driver small: cannot tell .* contract") as caught:
        faked(tmp_path, config)
    assert expected in str(caught.value)


def test_skein_plan_prints_the_services(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = PLACES.format(more=SERVER + 'requires = ["gpu"]')
    planned(tmp_path, SERVED + ASK, config)
    monkeypatch.chdir(tmp_path)
    assert main(["plan", "flows/test.skein"]) == 0
    out = capsys.readouterr().out
    assert "Services: line | name | contract | executor instance | tags | settings\n" in out
    assert '3 | small | served:Oracle | gpu | gpu | {"cards": 1, "memory": "1Gi"}\n' in out
    assert plan_flow(tmp_path / "flows/test.skein", root=tmp_path) == []
