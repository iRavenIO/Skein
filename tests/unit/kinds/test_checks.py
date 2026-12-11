from dataclasses import dataclass
from importlib.metadata import entry_points

from skein.kinds.scenario import ScenarioKind
from skein.kinds.start import StartKind
from skein.kinds.task import TaskKind
from skein.kinds.wait import WaitKind
from skein.kinds.watch import WatchKind
from skein.language.parser import parse
from skein.model.definitions import CapabilityDef, DriverDef, StepDef
from skein.model.feature import Feature

TABLE = {
    keyword: kind.name
    for kind in (StartKind(), TaskKind(), WaitKind(), WatchKind(), ScenarioKind())
    for keyword in kind.keywords
}


@dataclass
class View:
    feature: Feature
    contracts: dict[str, DriverDef]


def view(text: str) -> View:
    feature, problems = parse(text, TABLE)
    assert not problems and feature is not None
    return View(
        feature,
        {
            "service": DriverDef(
                "Contract",
                capabilities=(
                    CapabilityDef("read", True, True),
                    CapabilityDef("write", False, True),
                    CapabilityDef("post"),
                ),
            )
        },
    )


def step(kind: str, cap: str = "read") -> StepDef:
    return StepDef(
        "test:Step",
        {"start": "Start", "wait": "Wait", "watch": "Watch", "task": "Then"}[kind],
        kind,
        "work",
        drivers={"service": (cap,)},
    )


def test_kind_keyword_table_and_entry_points() -> None:
    assert TABLE == {
        "START": "start",
        "GIVEN": "task",
        "WHEN": "task",
        "THEN": "task",
        "WAIT": "wait",
        "WATCH": "watch",
        "RUN": "scenario",
        "GO": "scenario",
        "RETURN": "scenario",
        "FAIL": "scenario",
    }
    assert {ep.name for ep in entry_points(group="skein.kinds")} == {
        "start",
        "task",
        "wait",
        "watch",
        "scenario",
    }


def test_start_placement_and_read_only_capabilities() -> None:
    plan = view("FEATURE: Test\n  SCENARIO: Main\n    START work\n    START work\n")
    first, second = plan.feature.scenarios[0].lines
    assert StartKind().check(first, step("start"), plan) == []
    assert StartKind().check(second, step("start"), plan)[0].code == "K002"
    assert StartKind().check(first, step("start", "write"), plan)[0].code == "K003"


def test_start_is_the_first_root_line_or_the_first_line_of_the_first_scenario() -> None:
    with_root = view("FEATURE: T\n  START work\n  START again\n  SCENARIO: S\n    START third\n")
    root = with_root.feature.root
    assert root is not None
    assert StartKind().check(root.lines[0], step("start"), with_root) == []
    assert StartKind().check(root.lines[1], step("start"), with_root)[0].code == "K002"
    assert StartKind().check(with_root.feature.scenarios[0].lines[0], step("start"), with_root)
    after = view("FEATURE: T\n  THEN first\n  START work\n")
    assert StartKind().check(after.feature.root.lines[1], step("start"), after)[0].code == "K002"  # type: ignore[union-attr]
    second = view("FEATURE: T\n  SCENARIO: A\n    THEN a\n  SCENARIO: B\n    START b\n")
    assert (
        StartKind().check(second.feature.scenarios[1].lines[0], step("start"), second)[0].code
        == "K002"
    )


def test_wait_requires_safe_capabilities() -> None:
    plan = view("FEATURE: Test\n  SCENARIO: Main\n    WAIT work\n")
    line = plan.feature.scenarios[0].lines[0]
    assert WaitKind().check(line, step("wait", "write"), plan) == []
    assert WaitKind().check(line, step("wait", "post"), plan)[0].code == "K005"


def test_watch_placement_events_and_blocking() -> None:
    plan = view("FEATURE: Test\n  BACKGROUND:\n    WATCH work\n  SCENARIO: Main\n    WATCH work\n")
    line = plan.feature.background.watch_lines[0]
    definition = StepDef(
        "test:Watch", "Watch", "watch", "work", events=("step.before",), blocking=True
    )
    assert WatchKind().check(line, definition, plan) == []
    assert WatchKind().check(plan.feature.scenarios[0].lines[0], definition, plan)[0].code == "K006"
    definition = StepDef("test:Watch", "Watch", "watch", "work", events=("unknown",), blocking=True)
    assert {p.code for p in WatchKind().check(line, definition, plan)} == {"K007", "K008"}


def test_control_target_and_background_task() -> None:
    plan = view(
        "FEATURE: Test\n  BACKGROUND:\n    THEN work\n  SCENARIO: Main\n    GO to [Missing]\n"
    )
    assert (
        TaskKind().check(plan.feature.background.watch_lines[0], step("task"), plan)[0].code
        == "K001"
    )
    assert ScenarioKind().check(plan.feature.scenarios[0].lines[0], None, plan)[0].code == "K004"
