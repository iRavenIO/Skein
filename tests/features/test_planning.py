import shutil
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.cli import main

SAMPLE = Path(__file__).resolve().parents[2] / "examples/skein_sample"
INPUTS = {"repo": "pet-shop", "mr_iid": 42, "event": "merge_request_event", "project": "pet-shop"}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "sample"
    shutil.copytree(
        SAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", "tests")
    )
    return root


def feature(root: Path, body: str) -> Path:
    path = root / "features/test.feature"
    path.write_text("FEATURE: Test\n" + body)
    return path


def local(root: Path, code: str) -> None:
    (root / "steps").mkdir(exist_ok=True)
    (root / "steps/local.py").write_text(code)
    config = root / "skein.toml"
    config.write_text(
        config.read_text().replace('steps = ["skein-sample"]', 'steps = ["steps/", "skein-sample"]')
    )


def codes(root: Path, path: Path) -> set[str]:
    return {problem.code for problem in Skein(root).plan(path, INPUTS).problems}


def test_sample_features_plan(project: Path) -> None:
    sk = Skein(project)
    assert not sk.problems
    for path in sk.features():
        assert not sk.plan(path, INPUTS).problems
    assert not sk.check(strict=True)


def test_row_30_unknown_line(project: Path, capsys: Any) -> None:
    path = feature(project, "  SCENARIO: Main\n    THEN collect the changed file of 42\n")
    assert main(["plan", str(path)]) == 2
    output = capsys.readouterr().out
    assert "Closest patterns:" in output
    hint = output.split("Closest patterns: ", 1)[1].splitlines()[0]
    assert len(hint.split("; ")) == 3


def test_row_31_two_patterns_in_one_source(project: Path) -> None:
    local(
        project,
        "from skein import then\n"
        '@then("score the check {check}")\ndef first(ctx, check):\n    """First."""\n'
        '@then("score the check {check}")\ndef second(ctx, check):\n    """Second."""\n',
    )
    path = feature(project, "  SCENARIO: Main\n    THEN score the check tests\n")
    assert "P001" in codes(project, path)


def test_row_32_local_shadows_package(project: Path) -> None:
    local(
        project,
        "from skein import then, Result\n"
        '@then("score the check {check}", outputs={"value": int})\n'
        'def local_score(ctx, check):\n    """Local score."""\n'
        '    return Result(0, outputs={"value": 99})\n',
    )
    path = feature(project, "  SCENARIO: Main\n    THEN score the check tests\n")
    result = Skein(project).plan(path)
    assert not result.problems and result.lines[0].ref_name == "local_score"
    step_id = result.lines[0].step_id
    assert step_id is not None
    assert "local_score" in step_id
    # Actual execution is added with the inline engine in stage 3.


def test_row_33_unused_installed_package(project: Path, monkeypatch: Any) -> None:
    from importlib.metadata import entry_points as real

    import skein.registry.discover as discover

    clash = EntryPoint("clash", "module_that_must_not_be_imported", "skein.steps")
    unused = SimpleNamespace(value=clash.value, dist=SimpleNamespace(name="unused-steps"))
    monkeypatch.setattr(
        discover,
        "entry_points",
        lambda **kwargs: (
            [*real(**kwargs), unused] if kwargs.get("group") == "skein.steps" else real(**kwargs)
        ),
    )
    path = feature(project, "  SCENARIO: Main\n    THEN score the check tests\n")
    result = Skein(project).plan(path)
    assert not result.problems
    step_id = result.lines[0].step_id
    assert step_id is not None
    assert step_id.startswith("skein_sample.steps.score:")


def test_row_34_missing_dependencies_reported_together(project: Path, monkeypatch: Any) -> None:
    monkeypatch.delenv("SKEIN_SAMPLE_REQUIRED", raising=False)
    local(
        project,
        "from skein import then\n"
        '@then("broken dependencies", drivers={"missing": ["read"], "gitlab": ["missing"]},'
        ' env=["SKEIN_SAMPLE_REQUIRED"], needs=["gpu"])\n'
        'def broken(ctx):\n    """Missing dependencies."""\n',
    )
    path = feature(project, "  SCENARIO: Main\n    THEN broken dependencies\n")
    assert {"P015", "P016", "P017", "P018"} <= codes(project, path)


def test_row_35_reference_never_produced(project: Path) -> None:
    path = feature(project, "  SCENARIO: Main\n    THEN score the check {missing.value}\n")
    assert "D001" in codes(project, path)


def test_row_36_reference_on_some_paths(project: Path) -> None:
    path = feature(
        project,
        "  SCENARIO: Main\n    THEN judge the fix with the rubric\n"
        "      ON [rejected]\n        GO to [Use]\n    GO to [Produce]\n"
        "  SCENARIO: Produce\n    THEN score the check tests\n    GO to [Use]\n"
        "  SCENARIO: Use\n    THEN comment {produce.score.value} on 42\n",
    )
    assert "D002" in codes(project, path)
    path.write_text(path.read_text().replace("{produce.score.value}", "{produce.score.value?}"))
    assert not Skein(project).plan(path).problems


def test_row_37_duplicate_and_reserved_names(project: Path) -> None:
    path = feature(
        project, "  SCENARIO: Main\n    THEN score the check tests\n    THEN score the check docs\n"
    )
    assert "P010" in codes(project, path)
    path.write_text(path.read_text() + "      AS [input]\n")
    assert "P011" in codes(project, path)


def test_row_38_uncapped_jump_back(project: Path) -> None:
    path = feature(project, "  SCENARIO: Main\n    GO to [Main]\n")
    assert "P013" in codes(project, path)


def test_row_39_unsafe_retry(project: Path) -> None:
    path = feature(
        project, "  SCENARIO: Main\n    THEN comment hello on 42\n      RETRY 2 TIMES EVERY 1 s\n"
    )
    assert "P020" in codes(project, path)


def test_row_40_missing_description(project: Path) -> None:
    local(project, 'from skein import then\n@then("no description")\ndef bare(ctx):\n    pass\n')
    path = feature(project, "  SCENARIO: Main\n    THEN no description\n")
    assert "P021" in codes(project, path)


def test_row_48_invalid_keyword_placement(project: Path) -> None:
    for line in ("score the check tests", "WATCH every step", "AND score the check tests"):
        path = feature(project, f"  SCENARIO: Main\n    {line}\n")
        assert Skein(project).plan(path).problems


def test_row_49_keyword_selects_step(project: Path) -> None:
    local(
        project,
        "from skein import then, wait\n"
        '@then("same sentence")\ndef task(ctx):\n    """Task."""\n'
        '@wait("same sentence")\ndef poll(ctx):\n    """Poll."""\n',
    )
    path = feature(project, "  SCENARIO: Main\n    THEN same sentence\n    WAIT same sentence\n")
    result = Skein(project).plan(path)
    assert not result.problems
    assert [line.ref_name for line in result.lines] == ["task", "poll"]
    assert [line.line.kind for line in result.lines] == ["task", "wait"]


def test_row_50_recursive_calls(project: Path) -> None:
    for body in (
        "  SCENARIO: Main\n    RUN [Main]\n",
        "  SCENARIO: Main\n    RUN [Other]\n  SCENARIO: Other\n    RUN [Main]\n",
    ):
        assert "P014" in codes(project, feature(project, body))


def test_row_58_executor_instances_and_overrides(
    project: Path, capsys: Any, monkeypatch: Any
) -> None:
    local(
        project,
        "from skein import then\n"
        '@then("heavy", needs=["gpu"])\ndef heavy(ctx):\n    """Heavy work."""\n'
        '@then("light")\ndef light(ctx):\n    """Light work."""\n'
        '@then("overridden", needs=["gpu"])\ndef overridden(ctx):\n    """Overridden."""\n',
    )
    config = project / "skein.toml"
    config.write_text(
        config.read_text().replace(
            '[executors.local]\ntype = "local"\noffers = ["network:internal"]',
            '[needs]\ndefault=["network:internal"]\n'
            '[executors]\norder=["small", "large"]\n'
            '[executors.small]\ntype="local"\noffers=["network:internal"]\n'
            '[executors.large]\ntype="local"\noffers=["network:internal", "gpu"]\n'
            "[steps.overridden]\nneeds=[]",
        )
    )
    path = feature(
        project, "  SCENARIO: Main\n    THEN heavy\n    THEN light\n    THEN overridden\n"
    )
    result = Skein(project).plan(path)
    assert not result.problems
    assert [line.executor for line in result.lines] == ["large", "small", "small"]
    assert [line.tags for line in result.lines] == [
        ("network:internal", "gpu"),
        ("network:internal",),
        ("network:internal",),
    ]
    assert main(["plan", str(path)]) == 0
    output = capsys.readouterr().out
    assert "heavy | large" in output and "overridden | small" in output
    monkeypatch.chdir(project)
    assert main(["list", "steps", "--json"]) == 0
    assert '"pattern": "heavy"' in capsys.readouterr().out
