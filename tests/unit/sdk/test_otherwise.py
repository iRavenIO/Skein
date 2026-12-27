"""`@otherwise`, `Otherwise` and `Skip` (T21.2)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

import skein
from skein import Otherwise, Result, Retry, Skip, otherwise, then
from skein.lint.steps import l012
from skein.registry.catalog import KIND_ORDER
from skein.wiki import home_page


def test_the_decorator_and_the_class_agree() -> None:
    @otherwise(
        "the standard answer for {label} is taken",
        params={"label": "the label"},
        outputs={"text": str, "sure": bool},
        drivers={"files": ["read_text"]},
        codes={2: "none"},
        retry=Retry(3, "2s"),
        timeout="10s",
        examples=["OTHERWISE the standard answer for billing is taken"],
    )
    def standard_answer(ctx: Any, label: str) -> Result | Skip:
        """Take the fixed answer."""
        return Result(0)

    class StandardAnswer(Otherwise):
        """Take the fixed answer."""

        pattern = "the standard answer for {label} is taken"
        params = {"label": "the label"}
        outputs = {"text": str, "sure": bool}
        drivers = {"files": ["read_text"]}
        codes = {2: "none"}
        retry = Retry(3, "2s")
        timeout = "10s"
        examples = ["OTHERWISE the standard answer for billing is taken"]

        def run(self, ctx: Any, label: str) -> Result | Skip:
            return Result(0)

    one, two = standard_answer.to_def(), StandardAnswer.to_def()
    assert (one.keyword, one.kind) == ("Otherwise", "otherwise")
    assert replace(one, id="", source_file="") == replace(two, id="", source_file="")


def test_it_has_the_fields_and_the_methods_of_then() -> None:
    """Every field of `@then`, with the same default."""

    @then("a")
    def a(ctx: Any) -> None:
        """Do it."""

    @otherwise("a")
    def b(ctx: Any) -> None:
        """Do it."""

    one, two = a.to_def(), b.to_def()
    assert replace(one, id="", name="", keyword="", kind="") == replace(
        two, id="", name="", keyword="", kind=""
    )

    class Both(Otherwise):
        """Do it."""

        pattern = "b"

        def run(self, ctx: Any) -> None: ...
        def on_failure(self, ctx: Any) -> None: ...
        def cleanup(self, ctx: Any) -> None: ...

    assert Both.to_def().methods == {"run", "on_failure", "cleanup"}


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(TypeError, match="unknown step fields: poll"):
        otherwise("a", poll="1s")


def test_lint_the_catalog_and_the_pages_know_the_kind() -> None:
    @otherwise("a", examples=["OTHERWISE a", "THEN a"])
    def last(ctx: Any) -> None:
        """Do it."""

    item: Any = SimpleNamespace(definition=last.to_def(), cls=last, module=skein)
    assert [p.message for p in l012(item)] == [
        "step last: the example 'THEN a' does not start with OTHERWISE"
    ]
    entry = {"kind": "step", "name": "last", "page": "step-last.md", "line": "Do it."}
    assert "## Otherwise steps" in home_page(["x"], [{**entry, "step_kind": "otherwise"}])
    assert "Otherwise" not in home_page(["x"], [{**entry, "step_kind": "task"}])
    assert KIND_ORDER[-1] == "otherwise"


def test_skip_has_a_reason() -> None:
    assert Skip("nothing to do").reason == "nothing to do"
    for wrong in ("", "  ", None, 3):
        with pytest.raises((TypeError, ValueError), match="reason"):
            Skip(wrong)  # type: ignore[arg-type]


def test_the_names_are_exported() -> None:
    assert {"otherwise", "Otherwise", "Skip"} <= set(skein.__all__)
