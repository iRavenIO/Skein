from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from skein.model.definitions import ParamDef, RetryPolicy
from skein.sdk.step import (
    File,
    Given,
    Retry,
    Start,
    Step,
    Then,
    Wait,
    Watch,
    When,
    given,
    start,
    then,
    wait,
    watch,
    when,
)


def test_decorator_and_class_definitions_agree() -> None:
    @then(
        "collect {mr:int}",
        params={"mr": "merge request"},
        outputs={"files": list[File]},
        drivers={"gitlab": ["changed_files"]},
        codes={2: "empty"},
        retry=Retry(3, "2s"),
        examples=["THEN collect 42"],
        needs=["network:internal"],
    )
    def collect(ctx: Any, mr: int) -> int:
        """Collect the changed files."""
        return mr

    class Collect(Then):
        """Collect the changed files."""

        pattern = "collect {mr:int}"
        params = {"mr": "merge request"}
        outputs = {"files": list[File]}
        drivers = {"gitlab": ["changed_files"]}
        codes = {2: "empty"}
        retry = Retry(3, "2s")
        examples = ["THEN collect 42"]
        needs = ["network:internal"]

        def run(self, ctx: Any, mr: int) -> int:
            return mr

    function_def, class_def = collect.to_def(), Collect.to_def()
    assert replace(function_def, id=class_def.id) == class_def
    assert function_def.params == (ParamDef("mr", "int", "merge request"),)
    assert function_def.outputs == {"files": "list[File]"}
    assert function_def.retry == RetryPolicy(3, 2)
    assert collect.fn(None, 42) == 42
    instance: Any = collect()
    assert instance.run(None, mr=42) == 42


@pytest.mark.parametrize(
    "base,decorator,keyword,kind,timeout",
    [
        (Start, start, "Start", "start", 60),
        (Given, given, "Given", "task", 300),
        (When, when, "When", "task", 300),
        (Then, then, "Then", "task", 300),
        (Wait, wait, "Wait", "wait", 3600),
        (Watch, watch, "Watch", "watch", 60),
    ],
)
def test_defaults(
    base: type[Step],
    decorator: Callable[..., Callable[[Callable[..., Any]], Any]],
    keyword: str,
    kind: str,
    timeout: float,
) -> None:
    @decorator("do the work")
    def do_work(ctx: Any) -> None:
        """Do the work."""

    definition = do_work.to_def()
    assert issubclass(do_work, base)
    assert definition.keyword == keyword
    assert definition.kind == kind
    assert definition.timeout_s == timeout
    assert definition.retry is None
    assert definition.name == "do_work"
    assert definition.methods == frozenset({base.required_method})
    if base is Wait:
        assert definition.poll_s == 30
        assert definition.check_timeout_s == 60
    if base is Watch:
        assert definition.only == ("Then", "Wait")
        assert definition.blocking is False


def test_wait_class_has_begin_and_hooks() -> None:
    class Approval(Wait):
        pattern = "for approval from {user}"

        def begin(self, ctx: Any, user: str) -> None: ...
        def check(self, ctx: Any, user: str) -> bool:
            return True

        def on_failure(self, ctx: Any, error: Any) -> None: ...
        def cleanup(self, ctx: Any) -> None: ...

    assert Approval.to_def().methods == frozenset({"begin", "check", "on_failure", "cleanup"})


@pytest.mark.parametrize(
    "base,method", [(Then, "check"), (Start, "cleanup"), (Wait, "run"), (Watch, "begin")]
)
def test_forbidden_methods_fail_at_class_definition(base: type[Step], method: str) -> None:
    with pytest.raises(TypeError, match="does not allow"):
        type("Invalid", (base,), {method: lambda *args: None})


@pytest.mark.parametrize("base", [Start, Given, When, Then, Wait, Watch])
def test_missing_required_method_fails_at_class_definition(base: type[Step]) -> None:
    with pytest.raises(TypeError, match="must define"):
        type("Invalid", (base,), {"pattern": "do something"})


def test_unknown_parameters_and_missing_pattern_parameters() -> None:
    with pytest.raises(TypeError, match="not in the pattern"):

        @then("do work")
        def invalid(ctx: Any, extra: int = 0) -> None: ...

    with pytest.raises(TypeError, match="missing from run"):

        @then("use {x}")
        def missing(ctx: Any) -> None: ...

    with pytest.raises(TypeError, match="not in the pattern"):

        @start("filter work")
        def missing_default(ctx: Any, event: str) -> None: ...


def test_start_extra_inputs_have_defaults() -> None:
    @start("filter {repo}")
    def opened(ctx: Any, repo: str, event: str = "", project: str = "") -> None: ...

    assert opened.to_def().extra_params == ("event", "project")


def test_text_and_watch_event_parameters() -> None:
    @then("judge the fix")
    def judge(ctx: Any, text: str) -> None: ...

    @watch("every step", events=["step.after"])
    def observe(ctx: Any, event: Any) -> None: ...

    assert judge.to_def().extra_params == ()
    assert observe.to_def().events == ("step.after",)


def test_missing_description_is_not_an_import_error() -> None:
    @then("do work")
    def no_description(ctx: Any) -> None: ...

    assert no_description.to_def().description == ""


def test_snake_case_names_and_docstring_first_line() -> None:
    class HTTPReviewStep(Then):
        """Review a request.

        Further details.
        """

        pattern = "review"

        def run(self, ctx: Any) -> None: ...

    assert HTTPReviewStep.to_def().name == "http_review_step"
    assert HTTPReviewStep.to_def().description == "Review a request."


def test_decorated_step_can_be_subclassed_with_hooks() -> None:
    @then("classify {text}")
    def classify(ctx: Any, text: str) -> str:
        """Classify text."""
        return text

    # @then returns a class at runtime; mypy cannot use a decorated name as a base.
    class MyClassify(classify):  # type: ignore[valid-type,misc]
        def on_failure(self, ctx: Any, error: Any) -> None: ...

    assert MyClassify.to_def().methods == frozenset({"run", "on_failure"})
    assert MyClassify().run(None, text="hello") == "hello"


def test_unknown_decorator_field() -> None:
    with pytest.raises(TypeError, match="unknown step fields"):
        then("do work", timout="1s")


def test_custom_initializer_is_not_allowed() -> None:
    with pytest.raises(TypeError, match="initializer"):

        class Invalid(Then):
            def __init__(self) -> None: ...


def test_retry_policy_conversion() -> None:
    assert Retry(
        5, timedelta(seconds=3), backoff=3, max_delay="2min", retry_on=("failed",), unsafe_ok=True
    ).to_policy() == RetryPolicy(5, 3, 3, 120, ("failed",), True)


@pytest.mark.parametrize(
    "fields",
    [
        {"attempts": 0},
        {"attempts": True},
        {"delay": "later"},
        {"delay": "0s"},
        {"backoff": 0},
        {"backoff": float("inf")},
        {"max_delay": "-1s"},
        {"retry_on": ("high_risk",)},
    ],
)
def test_invalid_retry(fields: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        options: dict[str, Any] = {"attempts": 3, "delay": "2s"}
        Retry(**(options | fields))


def test_invalid_codes_and_parameter_descriptions() -> None:
    @then("do work", codes={1: "failed"})
    def bad_codes(ctx: Any) -> None: ...

    with pytest.raises(ValueError, match="2 to 99"):
        bad_codes.to_def()

    @then("use {x}", params={"y": "unknown"})
    def bad_params(ctx: Any, x: str) -> None: ...

    with pytest.raises(TypeError, match="unknown parameters"):
        bad_params.to_def()


def test_explicit_fields_and_definition_round_trip() -> None:
    from skein.model.definitions import StepDef
    from skein.model.serialize import from_json, to_json

    @then(
        "do work",
        name="work",
        description="Run the work.",
        default_needs=False,
        timeout="2s",
        dry_outputs={"done": True},
        outputs={"done": bool},
    )
    def work(ctx: Any) -> None: ...

    definition = work.to_def()
    assert definition.name == "work"
    assert definition.description == "Run the work."
    assert definition.default_needs is False
    assert definition.timeout_s == 2
    assert from_json(StepDef, to_json(definition)) == definition


def test_when_and_given_make_task_steps_that_the_task_keywords_all_match() -> None:
    @when("do it")
    def made_with_when(ctx: Any) -> None: ...

    @given("have it")
    def made_with_given(ctx: Any) -> None: ...

    for step, keyword in ((made_with_when, "When"), (made_with_given, "Given")):
        definition = step.to_def()
        assert (definition.keyword, definition.kind, definition.timeout_s) == (keyword, "task", 300)
    assert issubclass(When, Then) and issubclass(Given, Then)
    import skein

    assert (skein.Start, skein.Given, skein.start, skein.given) == (Start, Given, start, given)
