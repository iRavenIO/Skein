from dataclasses import dataclass
from typing import Any

import pytest

from skein import Driver, capability
from skein.sdk.driver import DriverError
from skein.sdk.fakes import fake


@dataclass(frozen=True)
class Answer:
    text: str
    data: Any


class Model(Driver):
    @capability(idempotent=True)
    def ask(self, prompt: str, limit: int = 10) -> str:
        """Answer."""
        raise NotImplementedError

    @capability(idempotent=True, answer_schema="schema")
    def structured(self, prompt: str, schema: dict[str, Any] | None) -> Answer:
        """Answer with JSON."""
        raise NotImplementedError

    @capability(idempotent=True, answer_schema="schema")
    def plain(self, schema: dict[str, Any]) -> Any:
        """JSON, as it is."""
        raise NotImplementedError

    def precheck(self, capability: str, params: dict[str, Any]) -> None:
        self.__dict__.setdefault("checked", []).append((capability, params))
        if params.get("prompt") == "":
            raise DriverError("the prompt is empty", kind="invalid_request")


class Real(Model):
    asked = 0

    def ask(self, prompt: str, limit: int = 10) -> str:
        self.asked += 1
        return prompt[:limit]


class Loud(Real):
    def ask(self, prompt: str, limit: int = 10) -> str:
        return super().ask(prompt, limit).upper()


class Mixin:
    def ask(self, prompt: str, limit: int = 10) -> str:
        raise AssertionError("the provider was called")


class Mixed(Mixin, Model):
    pass


def test_the_real_driver_is_checked_before_it_runs() -> None:
    driver = Real()
    with pytest.raises(DriverError, match="empty") as caught:
        driver.ask("")
    assert caught.value.kind == "invalid_request" and driver.asked == 0


def test_the_fake_is_checked_before_it_answers() -> None:
    driver = fake(Model, {"ask": "yes"})
    with pytest.raises(DriverError, match="empty"):
        driver.ask("")  # type: ignore[attr-defined]
    assert driver.calls == []


def test_a_method_from_a_mixin_is_checked() -> None:
    with pytest.raises(DriverError, match="empty"):
        Mixed().ask("")


def test_the_check_gets_every_parameter_with_its_default_once() -> None:
    driver = Loud()
    assert driver.ask("yes") == "YES"
    assert driver.__dict__["checked"] == [("ask", {"prompt": "yes", "limit": 10})]


def test_without_precheck_a_driver_works_as_before() -> None:
    class Plain(Driver):
        @capability(read_only=True)
        def read(self, key: str) -> str:
            """Read."""
            return key

    assert Plain().read("a") == "a"
    assert Plain.contract().capability("read") is not None


SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "team": {"type": "string", "enum": ["a", "b"]},
        "note": {"type": ["string", "null"]},
        "parts": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["team", "note"],
}


@pytest.mark.parametrize(
    "data",
    [
        {"team": "a", "note": None},
        {"team": "b", "note": "x", "parts": [1, 2]},
    ],
)
def test_a_scripted_answer_that_fits(data: dict[str, Any]) -> None:
    answers = {"structured": {"text": "", "data": data}, "plain": data}
    driver: Any = fake(Model, answers)
    assert driver.structured("p", SCHEMA).data == data
    assert driver.plain(SCHEMA) == data


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"team": "a"}, "answer.note: is required"),
        ({"team": "c", "note": None}, "answer.team: 'c' is not one of"),
        ({"team": "a", "note": 3}, "answer.note: 3 is not a string or null"),
        ({"team": "a", "note": None, "parts": [1, True]}, r"answer.parts\[1\]: True is not"),
        ([], "answer: \\[\\] is not an object"),
    ],
)
def test_a_scripted_answer_the_schema_refuses(data: Any, message: str) -> None:
    driver: Any = fake(Model, {"structured": {"text": "", "data": data}})
    with pytest.raises(DriverError, match=message) as caught:
        driver.structured("p", SCHEMA)
    assert caught.value.kind == "invalid_request"


def test_without_a_schema_nothing_is_checked() -> None:
    driver: Any = fake(Model, {"structured": {"text": "", "data": 1}})
    assert driver.structured("p", None).data == 1


def test_the_schema_parameter_must_exist() -> None:
    with pytest.raises(TypeError, match="wanted"):

        class Wrong(Driver):
            @capability(answer_schema="wanted")
            def ask(self, prompt: str) -> str:
                """Answer."""
                return prompt
