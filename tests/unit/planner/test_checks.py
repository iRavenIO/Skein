from dataclasses import replace
from types import SimpleNamespace

from skein.env.config import DriverBinding, ExecutorInstance, ProjectConfig
from skein.executors.base import BaseExecutor
from skein.model.definitions import CapabilityDef, DriverDef, RetryPolicy
from skein.planner.checks import (
    check_calls,
    check_description,
    check_environment,
    check_inputs,
    check_kinds,
    check_loops,
    check_names,
    check_requires,
    check_retry,
    place_line,
    required_inputs,
    resolve_drivers,
)
from tests.unit.planner.helpers import KINDS, build, line_of, step_of

CONTRACT = DriverDef(
    "service:Service",
    env=("SERVICE_URL", "SERVICE_TOKEN:secret"),
    capabilities=(CapabilityDef("read", True, True), CapabilityDef("post")),
)


def test_names_are_unique_and_never_reserved() -> None:
    graph, plan = build("""\
FLOW: Names
  SCENARIO: Main
    THEN collect
      AS [shared]
    THEN gather
      AS [shared]
    THEN fetch
      AS [run]
    THEN store
      AS [main]
    RUN [Helper]
    RUN [Helper]

  SCENARIO: Helper
    THEN help
""")
    problems = check_names(plan.feature, graph.lines, graph)
    assert [p.code for p in problems] == ["P010", "P011", "P010", "P010"]
    assert problems[0].message == "two lines are named shared"
    assert problems[2].message == "main is already the name of a scenario"
    assert problems[3].message == "two lines are named helper"


def test_a_scenario_may_not_use_a_reserved_name() -> None:
    graph, plan = build("FLOW: Names\n  SCENARIO: Run\n    THEN work\n")
    assert [p.code for p in check_names(plan.feature, graph.lines, graph)] == ["P011"]


def test_required_inputs_and_the_ones_that_are_missing() -> None:
    graph, plan = build(
        """\
FLOW: Inputs
  SCENARIO: Main
    START a merge request is opened in {input.repo}
    THEN collect {input.mr_iid} and {input.repo}
""",
        fields={"a_merge_request_is_opened_in": {"extra_params": ("event", "project")}},
    )
    start = step_of(plan, "a_merge_request_is_opened_in")
    assert required_inputs(graph.lines, start) == ("repo", "mr_iid", "event", "project")
    assert required_inputs(graph.lines, None) == ("repo", "mr_iid")
    missing = check_inputs(graph.lines, {"repo": "pet-shop"})
    assert [p.message for p in missing] == ["input mr_iid was not given"]
    assert missing[0].hint == "Run it with --input mr_iid=<value>."
    assert check_inputs(graph.lines, {"repo": "pet-shop", "mr_iid": 42}) == []


def test_a_jump_back_needs_a_cap() -> None:
    graph, _ = build("""\
FLOW: Loops
  SCENARIO: Main
    THEN fix
      ON [rejected]
        GO to [Main]
    THEN judge
      ON [high]
        GO to [Done]
    GO to [Main]

  SCENARIO: Done
    THEN finish
""")
    problems = check_loops(graph)
    assert [p.code for p in problems] == ["P013", "P013"]
    assert problems[0].message == "the route to 'Main' can come back to this line"
    location = problems[0].location
    assert location is not None
    assert location.line == 4
    assert problems[1].message == "GO to [Main] can come back to this line"
    graph, _ = build("""\
FLOW: Loops
  SCENARIO: Main
    THEN fix
      ON [rejected]
        GO to [Main] AT MOST 3 TIMES
""")
    assert check_loops(graph) == []


def test_a_jump_from_the_global_handler_back_into_the_feature_needs_a_cap() -> None:
    graph, _ = build("""\
FLOW: Loops
  BACKGROUND:
    ON [failed]
      GO to [Recover]
  SCENARIO: Main
    THEN work
  SCENARIO: Recover
    THEN repair
    GO to [Main]
""")
    problems = check_loops(graph)
    assert [p.code for p in problems] == ["P013"]
    assert problems[0].message == "GO to [Main] can come back to this line"
    graph, _ = build("""\
FLOW: Loops
  BACKGROUND:
    ON [failed]
      GO to [Recover]
  SCENARIO: Main
    THEN work
  SCENARIO: Recover
    THEN repair
      ON [rejected]
        GO to [Main] AT MOST 2 TIMES
""")
    assert check_loops(graph) == []


def test_a_forward_route_is_not_a_loop_when_the_back_edge_is_capped() -> None:
    graph, _ = build("""\
FLOW: Loops
  SCENARIO: Main
    THEN first
      ON [high]
        GO to [Later]
    THEN second
  SCENARIO: Later
    THEN third
      ON [rejected]
        GO to [Main] AT MOST 2 TIMES
""")
    assert check_loops(graph) == []


def test_a_scenario_may_not_reach_itself_through_a_call() -> None:
    graph, plan = build(
        """\
FLOW: Calls
  SCENARIO: Main
    RUN [A]

  SCENARIO: A
    THEN a
    GO to [B]

  SCENARIO OUTLINE: B
    RUN [A]
      AS [again]

    PER [x] IN {input.items}
""",
    )
    problems = check_calls(graph, plan.feature)
    assert [p.code for p in problems] == ["P014"]
    assert problems[0].message == "'A' can call itself: A calls A"
    graph, plan = build("""\
FLOW: Calls
  SCENARIO: Main
    RUN [A]
    RUN [B]

  SCENARIO: A
    RUN [C]

  SCENARIO: B
    RUN [C]

  SCENARIO: C
    THEN c
""")
    assert check_calls(graph, plan.feature) == []


def test_drivers_must_be_bound_and_offer_what_the_step_declares() -> None:
    graph, plan = build(
        """\
FLOW: Drivers
  SCENARIO: Main
    THEN read
    THEN post
    THEN other
      WITH [backup]
""",
        fields={
            "read": {"drivers": {"service": ("read",)}},
            "post": {"drivers": {"service": ("post",)}},
            "other": {"drivers": {"missing": ("read",)}},
        },
    )
    contracts = {"service": CONTRACT}
    safe, problems = resolve_drivers(line_of(graph, "read"), step_of(plan, "read"), contracts)
    assert problems == [] and safe.safe and safe.drivers == {"service": "service"}
    unsafe, problems = resolve_drivers(line_of(graph, "post"), step_of(plan, "post"), contracts)
    assert problems == [] and not unsafe.safe
    other, problems = resolve_drivers(line_of(graph, "other"), step_of(plan, "other"), contracts)
    assert [p.code for p in problems] == ["P015", "P015"] and not other.safe
    assert problems[0].message == "driver missing is not bound in skein.toml"
    assert problems[1].message == "driver backup is not bound in skein.toml"
    wrong = replace(step_of(plan, "read"), drivers={"service": ("delete",)})
    line, problems = resolve_drivers(line_of(graph, "read"), wrong, contracts)
    assert [p.code for p in problems] == ["P016"] and not line.safe
    assert problems[0].message == "service:Service has no capability delete"


def test_a_line_can_pick_another_binding_of_a_driver() -> None:
    graph, plan = build(
        "FLOW: Drivers\n  SCENARIO: Main\n    THEN read\n      WITH [backup]\n",
        fields={"read": {"drivers": {"service": ("read",)}}},
    )
    bound, problems = resolve_drivers(
        line_of(graph, "read"), step_of(plan, "read"), {"backup": CONTRACT}
    )
    assert problems == [] and bound.drivers == {"service": "backup"} and bound.safe


def test_declared_environment_variables_must_have_values() -> None:
    graph, plan = build(
        "FLOW: Env\n  SCENARIO: Main\n    THEN call\n",
        fields={"call": {"env": ("STEP_TOKEN:secret",), "drivers": {"service": ("read",)}}},
    )
    step = step_of(plan, "call")
    contracts = {"service": CONTRACT}
    bound, _ = resolve_drivers(line_of(graph, "call"), step, contracts)
    bindings = {"service": DriverBinding("service:Service", {"SERVICE_TOKEN": "PUBLIC_TOKEN"})}
    environment = {"SERVICE_URL": "https://example.com", "PUBLIC_TOKEN": "t"}
    problems = check_environment(bound, step, contracts, bindings, environment)
    assert [p.message for p in problems] == ["environment variable STEP_TOKEN is not set"]
    assert (
        check_environment(bound, step, contracts, bindings, {**environment, "STEP_TOKEN": "s"})
        == []
    )
    assert len(check_environment(bound, step, contracts, bindings, {})) == 3


def placement_config() -> ProjectConfig:
    return ProjectConfig(
        default_needs=("container",),
        executor_order=("laptop", "argo", "gpu"),
        executors={
            "laptop": ExecutorInstance("laptop", "local"),
            "argo": ExecutorInstance(
                "argo",
                "local",
                ("container", "size:large", "network:internal"),
                {"namespace": "skein"},
                {"size:large": {"cpu": "4"}, "network:internal": {"cpu": "4"}},
            ),
            "gpu": ExecutorInstance("gpu", "local", ("container", "gpu")),
        },
    )


class Enforcing(BaseExecutor):
    enforces = frozenset({"size:large"})


def test_a_line_goes_to_the_first_instance_that_offers_all_of_its_tags() -> None:
    config = placement_config()
    graph, plan = build(
        """\
FLOW: Placement
  REQUIRES [network:internal]
  SCENARIO: Main
    THEN train
    THEN light
""",
        fields={"train": {"needs": ("size:large",)}, "light": {"default_needs": False}},
    )
    executors = {name: BaseExecutor(instance) for name, instance in config.executors.items()}
    executors["argo"] = Enforcing(config.executors["argo"])
    bound, problems = place_line(
        line_of(graph, "train"),
        step_of(plan, "train"),
        {"flow": plan.feature.requires},
        config,
        executors,
    )
    assert problems == []
    assert bound.executor == "argo"
    assert bound.tags == ("container", "size:large", "network:internal")
    assert bound.settings == {"namespace": "skein", "cpu": "4"}
    assert bound.not_enforced == ("container", "network:internal")
    light, problems = place_line(
        line_of(graph, "light"), step_of(plan, "light"), {}, config, executors
    )
    assert problems == [] and light.executor == "laptop" and light.tags == ()


def test_tags_without_an_instance_and_tags_that_disagree() -> None:
    config = placement_config()
    graph, plan = build(
        "FLOW: Placement\n  REQUIRES [network:internal]\n  SCENARIO: Main\n    THEN train\n",
        fields={"train": {"needs": ("gpu",)}},
    )
    executors = {name: BaseExecutor(instance) for name, instance in config.executors.items()}
    bound, problems = place_line(
        line_of(graph, "train"),
        step_of(plan, "train"),
        {"flow": plan.feature.requires},
        config,
        executors,
    )
    assert [p.code for p in problems] == ["P018"]
    assert problems[0].message == "no executor instance offers container, gpu, network:internal"
    assert bound.executor is None and bound.tags == ("container", "gpu", "network:internal")

    config.executors["argo"].tag_settings["network:internal"]["cpu"] = "8"
    graph, plan = build(
        "FLOW: Placement\n  REQUIRES [network:internal]\n  SCENARIO: Main\n    THEN train\n",
        fields={"train": {"needs": ("size:large",)}},
    )
    bound, problems = place_line(
        line_of(graph, "train"),
        step_of(plan, "train"),
        {"flow": plan.feature.requires},
        config,
        executors,
    )
    assert [p.code for p in problems] == ["P019"]
    assert problems[0].message == "tags size:large and network:internal set cpu differently"
    assert bound.executor == "argo"


def test_a_tag_that_no_instance_offers_is_reported_where_it_is_written() -> None:
    config = placement_config()
    graph, plan = build(
        "FLOW: Placement\n  SCENARIO: Main\n    THEN train\n      REQUIRES [gpus]\n",
        fields={"train": {"default_needs": False}},
    )
    executors = {name: BaseExecutor(instance) for name, instance in config.executors.items()}
    bound, problems = place_line(
        line_of(graph, "train"), step_of(plan, "train"), {}, config, executors
    )
    assert problems == [] and bound.executor is None
    problems = check_requires(plan.feature, config)
    assert [p.code for p in problems] == ["P022"]
    assert problems[0].message == "no executor instance offers the tag gpus"
    assert problems[0].hint == "Did you mean [gpu]?"


def test_retry_needs_a_step_that_is_safe_to_repeat() -> None:
    graph, plan = build(
        """\
FLOW: Retry
  SCENARIO: Main
    THEN post
      RETRY 3 TIMES EVERY 2 s
    THEN read
      RETRY 3 TIMES EVERY 2 s
    THEN write
""",
        fields={
            "post": {"drivers": {"service": ("post",)}},
            "read": {"drivers": {"service": ("read",)}},
            "write": {"drivers": {"service": ("post",)}},
        },
    )
    contracts = {"service": CONTRACT}
    unsafe, _ = resolve_drivers(line_of(graph, "post"), step_of(plan, "post"), contracts)
    problems = check_retry(unsafe, step_of(plan, "post"))
    assert [p.code for p in problems] == ["P020"]
    safe, _ = resolve_drivers(line_of(graph, "read"), step_of(plan, "read"), contracts)
    assert check_retry(safe, step_of(plan, "read")) == []
    allowed = replace(step_of(plan, "post"), retry=RetryPolicy(3, 2.0, unsafe_ok=True))
    assert check_retry(unsafe, allowed) == []
    plain, _ = resolve_drivers(line_of(graph, "write"), step_of(plan, "write"), contracts)
    assert check_retry(plain, step_of(plan, "write")) == []
    asking = replace(step_of(plan, "write"), retry=RetryPolicy(3, 2.0))
    assert [p.code for p in check_retry(plain, asking)] == ["P020"]


def test_every_step_has_a_description() -> None:
    graph, plan = build("FLOW: Docs\n  SCENARIO: Main\n    THEN work\n")
    step = step_of(plan, "work")
    bound = line_of(graph, "work")
    assert check_description(bound, step) == []
    problems = check_description(bound, replace(step, description="  "))
    assert [p.code for p in problems] == ["P021"]
    assert problems[0].message == "step work has no description"


def test_each_kind_checks_its_own_lines() -> None:
    graph, plan = build("""\
FLOW: Kinds
  BACKGROUND:
    WATCH every step

  SCENARIO: Main
    THEN work
    START late
""")
    view = SimpleNamespace(feature=plan.feature, contracts={})
    problems = check_kinds(graph.lines, plan.steps, KINDS, view)
    assert [p.code for p in problems] == ["K002", "K007"]
