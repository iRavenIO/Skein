"""`once`: the natural key of what a step does (docs/05 · Once)."""

import inspect
import re
from typing import Any

import pytest

from skein.language.parser import parse
from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.definitions import StepDef
from skein.model.plan import BoundLine
from skein.model.serialize import to_json
from skein.planner.bind import bind_line
from skein.sdk.contract import step_hash
from skein.sdk.step import Then, then


def defined(once: str, pattern: str = "mail {subject} to {to}") -> StepDef:
    def mail(ctx: Any, **values: Any) -> None:
        """Mail."""

    names = ["ctx", *re.findall(r"\{(\w+)", pattern)]
    kind = inspect.Parameter.POSITIONAL_OR_KEYWORD
    signature = inspect.Signature([inspect.Parameter(name, kind) for name in names])
    mail.__signature__ = signature  # type: ignore[attr-defined]
    return then(pattern, once=once)(mail).to_def()


def test_it_is_in_the_definition_and_its_hash() -> None:
    with_key, without = defined("{to} {subject}"), defined("")
    assert with_key.once == "{to} {subject}"
    assert step_hash(with_key) != step_hash(without)
    assert "once" not in to_json(without)

    class Mail(Then):
        """Mail."""

        pattern = "mail {to}"
        once = "{to}"

        def run(self, ctx: Any, to: str) -> None: ...

    assert Mail.to_def().once == "{to}"


@pytest.mark.parametrize(
    ("once", "pattern", "message"),
    [
        ("always", "mail {to}", "names no parameter"),
        ("{to} {topic}", "mail {to}", "topic"),
        ("{to} {data}", "mail {data:json} to {to}", "beside other text"),
        ("day {data}", "read {data:file}", "beside other text"),
    ],
)
def test_a_wrong_template_is_no_step(once: str, pattern: str, message: str) -> None:
    with pytest.raises(TypeError, match=message):
        defined(once, pattern)


def bound(once: str, line: str, pattern: str = "mail {subject} to {to}") -> Binding | None:
    text = f"FLOW: Test\n  THEN {line}\n    AS [sent]\n"
    feature, problems = parse(text, {"THEN": "task"}, "t.skein")
    assert feature is not None and feature.root is not None and not problems
    found = bind_line(feature.root.lines[0], defined(once, pattern))
    assert isinstance(found, BoundLine)
    return found.once


def test_a_bare_once_takes_the_template() -> None:
    line = "mail Hello to {input.who}\n    ONCE"
    assert bound("{to} {subject}", line) == Template((Reference("input", ("who",)), " ", "Hello"))
    assert bound("{to}", line) == Reference("input", ("who",))
    assert bound("{subject}", line) == Literal("Hello")
    assert bound("{to}: {n}", "mail 3 to x\n    ONCE", "mail {n:int} to {to}") == Template(
        ("x", ": ", "3")
    )


def test_a_value_on_the_line_wins() -> None:
    line = "mail Hello to {input.who}\n    ONCE for {input.day}"
    assert bound("{to} {subject}", line) == Reference("input", ("day",))


def test_without_once_the_template_means_nothing() -> None:
    assert bound("{to}", "mail Hello to x") is None
    assert bound("", "mail Hello to x\n    ONCE") is None
