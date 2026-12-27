"""One planner-level test for each problem code that only had tests at other layers (T10.11)."""

from dataclasses import replace
from pathlib import Path

from skein.env.config import load_config
from skein.model.binding import Literal
from skein.model.definitions import CapabilityDef, DriverDef, ParamDef
from skein.planner.checks import check_dry_run, check_environment, check_routes, resolve_drivers
from skein.planner.inputs import check_paths
from skein.planner.validation import check_step_imports
from skein.registry import Registry
from tests.unit.planner.helpers import build, line_of, step_of

READ_ONLY = DriverDef("service:Service", capabilities=(CapabilityDef("read", True, True),))
CHANGING = DriverDef("service:Service", capabilities=(CapabilityDef("post"),))


def test_p037_a_file_outside_the_project_is_missing(tmp_path: Path) -> None:
    graph, plan = build("FLOW: F\n  SCENARIO: Main\n    THEN read it\n")
    line = line_of(graph, "read_it")
    step = replace(step_of(plan, "read_it"), params=(ParamDef("path", "file"),))
    plan = replace(plan, steps={line.step_id or "": step})

    def codes(path: str) -> list[str]:
        found = check_paths(
            graph, [replace(line, params={"path": Literal(path)})], plan, tmp_path / "project"
        )
        return [p.code for p in found]

    assert codes("../outside.txt") == ["P037"]
    assert codes(str(tmp_path.parent)) == ["P037"]  # a folder is not a file
    # An earlier line may make a file inside the project; the worker reports a missing one.
    assert codes("inside.txt") == []


def test_p025_a_step_module_imports_io_directly_or_cannot_be_read(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("import socket\nfrom urllib.request import urlopen\nimport json\n")
    found = check_step_imports([bad])
    assert [(p.code, p.location.line if p.location else 0) for p in found] == [
        ("P025", 1),
        ("P025", 2),
    ]
    broken = tmp_path / "broken.py"
    broken.write_text("def (:\n")
    assert [p.code for p in check_step_imports([broken])] == ["P025"]
    good = tmp_path / "good.py"
    good.write_text("import json\n")
    assert check_step_imports([good]) == []


def test_p026_a_route_names_something_its_step_does_not_declare() -> None:
    graph, plan = build(
        "FLOW: F\n  SCENARIO: Main\n    THEN measure\n"
        "      ON [huge]\n        GO to [Main] AT MOST 1 TIMES\n"
        "      ON [7]\n        GO to [Main] AT MOST 1 TIMES\n  SCENARIO: Other\n    THEN done\n",
        fields={"measure": {"codes": {2: "big"}}},
    )
    problems = check_routes(graph.lines, plan.steps)
    assert [p.code for p in problems] == ["P026", "P026"]


def test_p027_a_secret_with_a_default_in_env() -> None:
    graph, plan = build(
        "FLOW: F\n  SCENARIO: Main\n    THEN call\n",
        fields={"call": {"env": ("API_KEY:secret",)}},
    )
    line, step = line_of(graph, "call"), step_of(plan, "call")
    problems = check_environment(line, step, {}, {}, {"API_KEY": "x"}, {"API_KEY": "oops"})
    assert [p.code for p in problems] == ["P027"]
    assert check_environment(line, step, {}, {}, {"API_KEY": "x"}, {}) == []


def test_p028_a_step_that_will_not_run_needs_complete_dry_outputs() -> None:
    graph, plan = build(
        "FLOW: F\n  SCENARIO: Main\n    THEN post it\n",
        outputs={"post_it": {"id": "int"}},
        fields={"post_it": {"drivers": {"service": ("post",)}}},
    )
    line, step = line_of(graph, "post_it"), step_of(plan, "post_it")
    bound, _ = resolve_drivers(line, step, {"service": CHANGING})
    assert [p.code for p in check_dry_run(bound, step, {"service": CHANGING})] == ["P028"]
    wrong = replace(step, dry_outputs={"id": "not a number"})
    assert [p.code for p in check_dry_run(bound, wrong, {"service": CHANGING})] == ["P028"]
    right = replace(step, dry_outputs={"id": 1})
    assert check_dry_run(bound, right, {"service": CHANGING}) == []
    reading = replace(step, drivers={"service": ("read",)})
    safe, _ = resolve_drivers(line, reading, {"service": READ_ONLY})
    assert check_dry_run(safe, reading, {"service": READ_ONLY}) == []


def test_r005_the_inline_executor_cannot_be_configured(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text('[executors.fast]\ntype = "inline"\n')
    registry = Registry(load_config(tmp_path), tmp_path)
    assert [p.code for p in registry.problems] == ["R005"]
    assert "inline executor is for tests" in registry.problems[0].message
