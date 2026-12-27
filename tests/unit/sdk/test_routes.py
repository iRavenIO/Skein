"""Route conditions against the result of a step."""

from typing import Any

from skein import then
from skein.language.keywords import parse_condition
from skein.model.result import Result
from skein.sdk.routes import matches


def test_contains_true_is_the_word_as_it_is_written() -> None:
    @then("look", outputs={"text": str, "words": list[str]})
    def look(ctx: Any) -> None: ...

    step = look.to_def()
    result = Result(0, outputs={"text": "it is true", "words": ["true"]})
    for name in ("text", "words"):
        condition = parse_condition(f"{name} contains true")
        assert condition is not None
        assert matches(condition, result, step)
