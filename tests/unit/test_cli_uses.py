"""`skein uses`: what the flows of a project use (docs/11 · What a project uses)."""

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from skein import Skein
from skein.cli import main
from tests.support.drivers import clean_environment  # noqa: F401
from tests.support.uses import OTHER, REVIEW, STEPS, TOML

SCHEMA = Path(__file__).parents[2] / "src/skein/planner/uses.schema.json"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "flows").mkdir()
    (tmp_path / "flows/review.skein").write_text(REVIEW)
    (tmp_path / "flows/other.skein").write_text(OTHER)
    (tmp_path / "skein.toml").write_text(TOML)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def document(capsys: pytest.CaptureFixture[str], *arguments: str) -> dict[str, Any]:
    assert main(["uses", *arguments]) == 0
    found = json.loads(capsys.readouterr().out)
    assert isinstance(found, dict)
    return found


def test_a_fixed_host_a_host_from_a_setting_and_a_host_from_an_input(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    found = document(capsys)
    assert found["hosts"] == [
        {"host": "api.example.com", "from": "flows/review.skein:7"},
        {"host": "fixed.example.com", "from": "flows/review.skein:3"},
    ]
    assert "gitlab_host" in found["settings"]
    unknown = [(item["from"], item["why"]) for item in found["unknown"] if item["of"] == "web"]
    assert unknown == [
        ("flows/other.skein:3", "the step gives it to the driver"),
        ("flows/review.skein:5", "built from an input"),
        ("flows/review.skein:8", "built from an input"),
    ]


def test_the_whole_document(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    found = document(capsys)
    assert found["v"] == 1
    assert found["flows"] == ["flows/other.skein", "flows/review.skein"]
    assert found["drivers"] == ["plain", "tracker", "web"]
    assert found["secrets"] == ["SKEIN_DRIVERS__TRACKER__TOKEN", "WEB_TOKEN"]
    assert found["settings"] == ["drivers.tracker.base_url", "gitlab_host", "team"]
    assert found["contracts"] == [
        {"name": "tests.support.uses:Plain", "values": []},
        {"name": "tests.support.uses:Tracker", "values": ["review.post"]},
        {"name": "tests.support.uses:Web", "values": []},
    ]


def test_a_value_that_is_built_and_a_driver_that_says_nothing(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    unknown = document(capsys)["unknown"]
    assert {
        "what": "value",
        "of": "tests.support.uses:Tracker",
        "from": "flows/review.skein:10",
        "why": "built from an input",
    } in unknown
    silent = [item for item in unknown if item["of"] == "plain"]
    assert [(item["what"], item["from"], item["why"]) for item in silent] == [
        ("host", "flows/other.skein:4", "the driver does not say")
    ]


def test_the_same_project_gives_the_same_bytes(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["uses"]) == 0
    first = capsys.readouterr().out
    assert main(["uses", str(project)]) == 0
    assert capsys.readouterr().out == first


def test_the_document_holds_to_its_schema(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schema = json.loads(SCHEMA.read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(document(capsys), schema, cls=jsonschema.Draft202012Validator)


def test_strict_makes_an_unknown_an_error(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["uses", "--strict"]) == 2
    printed = capsys.readouterr()
    assert json.loads(printed.out)["unknown"] and "cannot be known before a run" in printed.err


def test_strict_passes_when_all_is_known(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "flows/other.skein").unlink()
    text = "FLOW: Review\n  SCENARIO: Main\n    THEN fetch https://fixed.example.com/\n"
    (project / "flows/review.skein").write_text(text)
    assert main(["uses", "--strict"]) == 0
    assert json.loads(capsys.readouterr().out)["unknown"] == []


def test_a_flow_that_cannot_be_read_gives_no_document(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "flows/broken.skein").write_text("not a flow\n")
    assert main(["uses"]) == 2
    printed = capsys.readouterr()
    assert printed.out == "" and "broken.skein" in printed.err


def test_a_folder_that_is_no_project(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["uses", str(tmp_path)]) == 2
    assert "no skein.toml" in capsys.readouterr().err


def test_the_api_gives_the_document(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    found = Skein(project).uses()
    assert found.problems == () and found.document == document(capsys)
