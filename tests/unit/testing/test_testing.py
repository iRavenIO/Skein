import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from skein_sample.drivers import GitLab

from skein import Driver, capability
from skein.sdk.driver import DriverError
from skein.testing import contract_suite, fake, plan_flow, plugin, run_flow

ROOT = Path(__file__).parents[3]
FIXTURES = ROOT / "examples/skein_sample/fixtures"
STRAIGHT = (
    "FLOW: Straight\n"
    "  SCENARIO: Main\n"
    "    THEN collect the changed files of {input.mr_iid}\n"
    "    AND comment done on {input.mr_iid}\n"
)


@pytest.fixture
def straight(tmp_path: Path) -> Path:
    path = tmp_path / "straight.skein"
    path.write_text(STRAIGHT)
    return path


def test_run_flow_on_a_straight_line_sample_feature(straight: Path) -> None:
    gitlab = fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml")
    run = run_flow(straight, {"mr_iid": 42}, drivers={"gitlab": gitlab}, root=ROOT)
    assert run.status == "passed", run.explain()
    assert run.outputs("collect")["files"] == ["src/pay.py", "tests/test_pay.py"]
    assert ("post_note", {"mr": 42, "text": "done"}) in gitlab.calls
    assert run.dir is not None and not run.dir.is_relative_to(ROOT)
    assert json.loads((run.dir / "run.json").read_text())["status"] == "passed"


def test_run_flow_without_objects_uses_the_toml_bindings(straight: Path) -> None:
    run = run_flow(straight, {"mr_iid": 42}, root=ROOT)
    assert run.status == "passed", run.explain()
    assert run.dir is not None
    calls = (run.dir / "driver-state/gitlab/calls.jsonl").read_text().splitlines()
    assert ["post_note", {"mr": 42, "text": "done"}] in [json.loads(c) for c in calls]


def test_driver_objects_are_checked_against_their_contract(straight: Path) -> None:
    class Other(Driver):
        @capability(read_only=True)
        def changed_files(self, mr: int) -> list[str]:
            raise NotImplementedError

    run = run_flow(straight, {"mr_iid": 42}, drivers={"gitlab": fake(Other)}, root=ROOT)
    assert run.status == "invalid" and run.exit_status == 2
    assert any("has no capability" in problem.message for problem in run.problems)


def test_plan_flow_returns_problems(tmp_path: Path, straight: Path) -> None:
    assert plan_flow(straight, {"mr_iid": 42}, root=ROOT) == []
    bad = tmp_path / "bad.skein"
    bad.write_text("FLOW: Bad\n  SCENARIO: Main\n    THEN no such step\n")
    assert plan_flow(bad, root=ROOT)


def test_explain_names_the_path_and_the_failing_log(tmp_path: Path, straight: Path) -> None:
    gitlab = fake(GitLab, answers={"changed_files": ["a.py"], "diff": {"$raise": "gone"}})
    run = run_flow(straight, {"mr_iid": 42}, drivers={"gitlab": gitlab}, root=ROOT)
    assert run.status == "failed"
    explained = run.explain()
    assert "path: Main" in explained and "gone" in explained
    assert "log of 0001-collect:" in explained


def test_skein_project_copies_a_folder(skein_project: Any, tmp_path: Path) -> None:
    source = tmp_path / "source"
    (source / ".runs").mkdir(parents=True)
    (source / "skein.toml").write_text("")
    copied = skein_project(source)
    assert (copied / "skein.toml").exists() and not (copied / ".runs").exists()
    assert copied != source


class Echo(Driver):
    @capability(read_only=True)
    def echo(self, text: str, times: int) -> list[str]:
        raise NotImplementedError


class GoodEcho(Echo):
    def echo(self, text: str, times: int) -> list[str]:
        return [text] * times


class BadEcho(Echo):
    def echo(self, text: str, times: int) -> list[str]:
        return times  # type: ignore[return-value]


TestGoodEcho = contract_suite(Echo, GoodEcho)


def test_contract_suite_rejects_a_wrong_return_type() -> None:
    suite = contract_suite(Echo, BadEcho)()
    suite.test_implements_the_contract()
    with pytest.raises(AssertionError, match="echo returned 1"):
        suite.test_echo()


class Sized(Driver):
    """A contract with a check that the made-up samples do not pass."""

    def precheck(self, capability: str, params: dict[str, object]) -> None:
        if params["size"] != 7:
            raise DriverError("size must be 7", kind="invalid_request")

    @capability()
    def cut(self, size: int, text: str) -> str:
        """Cut a text."""
        return text[:size]


def test_contract_suite_takes_samples_for_a_contract_with_a_check() -> None:
    contract_suite(Sized, Sized, samples={"cut": {"size": 7}})().test_cut()
    with pytest.raises(DriverError, match="size must be 7"):
        contract_suite(Sized, Sized)().test_cut()


def test_contract_suite_reads_the_samples_of_a_fixture(tmp_path: Path) -> None:
    fixture = tmp_path / "sized.yaml"
    fixture.write_text("answers: {cut: te}\nsamples: {cut: {size: 7}}\n")
    contract_suite(Sized, lambda: fake(Sized, from_yaml=fixture), samples=fixture)().test_cut()
    fixture.write_text("answers: {cut: te}\n")  # none: the made-up samples
    with pytest.raises(DriverError, match="size must be 7"):
        contract_suite(Sized, lambda: fake(Sized, from_yaml=fixture), samples=fixture)().test_cut()
    fixture.write_text("answers: {cut: te}\nsamples: {cut: 7}\n")
    with pytest.raises(ValueError, match="maps a capability"):
        contract_suite(Sized, Sized, samples=fixture)


def test_contract_suite_names_a_sample_it_cannot_use() -> None:
    with pytest.raises(ValueError, match="no capability 'paste'"):
        contract_suite(Sized, Sized, samples={"paste": {}})
    with pytest.raises(ValueError, match="cut has no parameter 'length'"):
        contract_suite(Sized, Sized, samples={"cut": {"length": 1}})


def test_run_flow_writes_no_run_log_into_the_project(straight: Path) -> None:
    # A test helper must leave the project as it found it: the run log goes beside the
    # temporary runs folder, not into <project>/logs.
    logs = ROOT / "logs"
    existed = logs.exists()
    gitlab = fake(GitLab, from_yaml=FIXTURES / "gitlab.yaml")
    run = run_flow(straight, {"mr_iid": 42}, drivers={"gitlab": gitlab}, root=ROOT)
    assert run.status == "passed"
    assert run.log, "the run log is still written, outside the project"
    assert logs.exists() == existed


def test_run_flow_finds_the_project_above_a_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "inner"
    (project / "steps").mkdir(parents=True)
    (project / "skein.toml").write_text("")
    (project / "steps/s.py").write_text(
        'from skein import then\n\n\n@then("say a")\ndef say(ctx):\n    """Say a."""\n'
    )
    (project / "say.skein").write_text("FLOW: F\n  THEN say a\n")
    (tmp_path / "skein.toml").write_text("")  # another project, around the current folder
    monkeypatch.chdir(tmp_path)
    assert not plan_flow("inner/say.skein")
    assert run_flow("inner/say.skein").status == "passed"
    assert run_flow("say.skein", root=project).status == "passed"  # a given root still wins


def test_the_plugin_registers_its_mark() -> None:
    lines: list[tuple[str, str]] = []
    config = SimpleNamespace(addinivalue_line=lambda name, line: lines.append((name, line)))
    plugin.pytest_configure(cast(pytest.Config, config))
    assert [(name, line.split(":")[0]) for name, line in lines] == [("markers", "own_executor")]
