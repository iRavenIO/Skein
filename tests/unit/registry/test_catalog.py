"""The catalog, describe and step commands on the sample project."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.registry.catalog import catalog_json, catalog_markdown
from tests.features.support import SAMPLE, copy_sample

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture(scope="module")
def project() -> Skein:
    return Skein(SAMPLE)


def test_catalog_markdown_matches_the_golden_file(project: Skein) -> None:
    assert catalog_markdown(project.catalog()) == (GOLDEN / "catalog.md").read_text()


def test_catalog_json_matches_the_golden_file(project: Skein) -> None:
    assert catalog_json(project.catalog()) == (GOLDEN / "catalog.json").read_text()


def test_catalog_groups_steps_by_kind(project: Skein) -> None:
    kinds = [entry["kind"] for entry in project.catalog()]
    assert kinds == sorted(kinds, key=("start", "task", "wait", "watch", "otherwise").index)


def test_catalog_shows_keywords_in_capitals(project: Skein) -> None:
    text = catalog_markdown(project.catalog())
    assert "    START a merge request is opened in group/app" in text
    assert "## Start" in text and "## Task" in text


def test_cli_catalog(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.chdir(SAMPLE)
    assert main(["catalog", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads((GOLDEN / "catalog.json").read_text())
    assert main(["catalog"]) == 0
    assert capsys.readouterr().out == (GOLDEN / "catalog.md").read_text()


def test_describe_a_step_by_name(project: Skein) -> None:
    found = project.describe("assign")
    assert found.step is not None and found.step["id"] == "skein_sample.steps.assign:assign"
    assert found.bindings == {}
    assert found.markdown().startswith("## assign\n")


def test_describe_a_line_shows_how_each_parameter_is_bound(project: Skein) -> None:
    found = project.describe("THEN notify the channel {config.team.channel} about MR {input.mr}")
    assert found.step is not None and found.step["name"] == "notify"
    assert found.bindings == {
        "channel": "{config.team.channel}",
        "text": 'the text "MR {input.mr}"',
    }
    assert "| channel | {config.team.channel} |" in found.markdown()


def test_describe_unknown_text_is_a_problem(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], project: Skein
) -> None:
    found = project.describe("THEN fly to the moon")
    assert found.step is None and found.problems
    assert found.problems[0].code == "P002"
    monkeypatch.chdir(SAMPLE)
    assert main(["describe", "THEN fly to the moon"]) == 2
    assert "fly to the moon" in capsys.readouterr().err


def test_step_runs_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sample = copy_sample(tmp_path)
    project = Skein(sample)
    run = project.step("THEN comment hello on {input.mr}", {"mr": "42"}, executor="inline")
    assert (run.status, run.exit_status) == ("passed", 0), run.explain()
    assert run.path == ("(root)",)
    assert len(run.executions) == 1
    monkeypatch.chdir(sample)
    assert main(["step", "THEN assign 2 reviewers from {config.gitlab.group}"]) == 0
    assert "Run passed" in capsys.readouterr().out


def test_step_refuses_references_to_other_lines(tmp_path: Path) -> None:
    project = Skein(copy_sample(tmp_path))
    run = project.step("THEN comment {collect.files} on 42")
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert [p.code for p in run.problems] == ["P029"]
    assert "{collect.files}" in run.problems[0].message


def test_a_line_is_run_as_a_feature_with_one_root_line(tmp_path: Path) -> None:
    from skein.api import _line_feature

    path = _line_feature("THEN comment hello on 42", tmp_path)
    assert path.read_text() == "FLOW: skein step\n  THEN comment hello on 42\n"


def test_a_line_in_small_letters_is_s069(tmp_path: Path) -> None:
    run = Skein(copy_sample(tmp_path)).step("then comment hello on {input.mr}", {"mr": "42"})
    assert (run.status, run.exit_status) == ("invalid", 2)
    assert [p.code for p in run.problems] == ["S069"]
    assert run.problems[0].hint is not None and "THEN" in run.problems[0].hint
