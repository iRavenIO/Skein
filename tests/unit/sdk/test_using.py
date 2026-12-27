"""`using`: the sentence that says which driver of a step gets which binding (docs/05)."""

from typing import Any

import pytest

from skein.model.definitions import StepDef
from skein.model.serialize import to_json
from skein.sdk.contract import step_hash
from skein.sdk.step import Then, given, then, wait, watch, when
from skein.sdk.using import drivers_in, match_using

SENTENCE = "[writer] writes and [judge] checks"
DRIVERS = {"writer": ["ask"], "judge": ["ask"]}


def defined(using: str, drivers: dict[str, list[str]] = DRIVERS) -> StepDef:
    @then("work", drivers=drivers, using=using)
    def work(ctx: Any) -> None:
        """Work."""

    return work.to_def()


@pytest.mark.parametrize("decorator", [given, when, then, wait, watch])
def test_every_kind_of_step_line_takes_it(decorator: Any) -> None:
    def work(ctx: Any) -> None:
        """Work."""

    step = decorator("work", drivers=DRIVERS, using=SENTENCE)(work)
    assert step.to_def().using == SENTENCE


def test_it_is_a_class_attribute_too() -> None:
    class Work(Then):
        """Work."""

        pattern = "work"
        drivers = DRIVERS
        using = SENTENCE

        def run(self, ctx: Any) -> None:
            pass

    assert Work.to_def().using == SENTENCE


@pytest.mark.parametrize(
    ("using", "message"),
    [
        ("[writer] writes and [jury] checks", "jury is not in `drivers`"),
        ("[writer] writes and [writer] checks", "duplicate"),
        ("[writer][judge]", "separate"),
        ("the writer writes", r"in \[ \]"),
        ("[writer] writes {text}", r"in \[ \]"),
        ("[] writes", "is not in `drivers`"),
    ],
)
def test_a_sentence_that_cannot_be_read_does_not_load(using: str, message: str) -> None:
    with pytest.raises(TypeError, match=f"using: .*{message}"):
        defined(using)


def test_it_is_part_of_the_contract_of_the_step() -> None:
    plain, one = defined(""), defined(SENTENCE)
    other = defined("[writer] answers and [judge] checks")
    assert len({step_hash(plain), step_hash(one), step_hash(other)}) == 3


def test_a_step_without_it_keeps_its_hash() -> None:
    assert "using" not in to_json(defined(""))
    assert to_json(defined(SENTENCE))["using"] == SENTENCE


def test_the_words_are_matched_as_those_of_a_step_line() -> None:
    assert drivers_in(SENTENCE) == ("writer", "judge")
    found = {"writer": "fast", "judge": "smart"}
    names = ("fast", "smart")
    assert match_using(SENTENCE, "[fast] writes and [smart] checks", names) == found
    assert match_using(SENTENCE, "[fast]  writes  and [smart] checks", names) == found
    assert match_using(SENTENCE, "[fast] checks and [smart] writes", names) is None
    assert match_using(SENTENCE, "[fast] writes and [smart]", names) is None
    assert match_using("the model [writer]", "The model [fast]", ("fast",)) == {"writer": "fast"}
    three = "[a] writes and [b] and [c] checks"
    assert match_using(SENTENCE, three, ("a", "b", "c")) is None


def test_one_binding_may_go_to_two_drivers() -> None:
    found = match_using(SENTENCE, "[fast] writes and [fast] checks", ("fast", "fast"))
    assert found == {"writer": "fast", "judge": "fast"}
