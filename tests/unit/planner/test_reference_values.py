"""References to config, inputs and nested paths are checked at plan time (T10.8)."""

from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from tests.features.support import copy_sample, feature, local_steps

INPUTS = {"repo": "pet-shop", "mr_iid": 42, "event": "merge_request_event", "project": "pet-shop"}

STEPS = '''from skein import Result, then


@then("describe", outputs={"meta": dict, "name": str, "tags": list[str]})
def describe(ctx):
    """Describe."""
    return Result(0, outputs={"meta": {"size": 3}, "name": "x", "tags": []})


@then("take {count:int}")
def take(ctx, count):
    """Take a number."""


@then("use {label} and {ratio:float}")
def use(ctx, label, ratio):
    """Use two values."""
'''


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    root = copy_sample(tmp_path)
    local_steps(root, STEPS)
    return root


def problems(
    sample: Path, body: str, inputs: dict[str, Any] | None = None
) -> list[tuple[str, str]]:
    found = Skein(sample).plan(feature(sample, body), INPUTS if inputs is None else inputs).problems
    return [(p.code, p.message) for p in found]


def test_a_config_key_that_does_not_exist(sample: Path) -> None:
    found = problems(
        sample,
        "  SCENARIO: Main\n"
        "    THEN notify the channel {config.no_such_key} about {config.no_such_key}\n",
    )
    assert [code for code, _ in found] == ["D008", "D008"]
    assert "{config.no_such_key}" in found[0][1]


def test_a_nested_config_key_and_an_existing_one(sample: Path) -> None:
    assert (
        problems(
            sample, "  SCENARIO: Main\n    THEN notify the channel {config.team.channel} about x\n"
        )
        == []
    )
    found = problems(
        sample, "  SCENARIO: Main\n    THEN notify the channel {config.team.nope.deeper} about x\n"
    )
    assert [code for code, _ in found] == ["D008"]


def test_an_optional_config_reference_may_be_missing(sample: Path) -> None:
    assert (
        problems(
            sample, "  SCENARIO: Main\n    THEN notify the channel {config.no_such_key?} about x\n"
        )
        == []
    )


def test_a_config_value_of_the_wrong_type(sample: Path) -> None:
    found = problems(sample, "  SCENARIO: Main\n    THEN take {config.team.channel}\n")
    assert [code for code, _ in found] == ["D009"]
    assert problems(sample, "  SCENARIO: Main\n    THEN take {config.budget.tokens}\n") == []
    assert [
        c for c, _ in problems(sample, "  SCENARIO: Main\n    THEN take {config.owners}\n")
    ] == ["D009"]


def test_a_given_input_of_the_wrong_type(sample: Path) -> None:
    body = "  SCENARIO: Main\n    THEN take {input.count}\n"
    assert [c for c, _ in problems(sample, body, {**INPUTS, "count": "many"})] == ["D009"]
    assert problems(sample, body, {**INPUTS, "count": 3}) == []
    assert problems(sample, body, {**INPUTS, "count": "3"}) == []
    assert [c for c, _ in problems(sample, body, {**INPUTS, "count": True})] == ["D009"]
    assert [c for c, _ in problems(sample, body, {**INPUTS, "count": [1]})] == ["D009"]


def test_a_nested_path_into_an_output(sample: Path) -> None:
    ok = "  SCENARIO: Main\n    THEN describe\n    THEN take {describe.meta.size}\n"
    assert problems(sample, ok) == []
    bad = "  SCENARIO: Main\n    THEN describe\n    THEN use {describe.name.first} and 1.5\n"
    assert [c for c, _ in problems(sample, bad)] == ["D010"]
    bad_list = "  SCENARIO: Main\n    THEN describe\n    THEN use {describe.tags.first} and 1.5\n"
    assert [c for c, _ in problems(sample, bad_list)] == ["D010"]
