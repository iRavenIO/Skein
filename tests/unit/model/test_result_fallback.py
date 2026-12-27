import pytest

from skein import Result
from skein.model.serialize import from_json, to_json


def test_a_fallback_has_outputs_and_a_reason() -> None:
    result = Result.fallback({"label": "needs_human"}, "model refused")
    assert (result.code, result.outputs, result.message) == (
        0,
        {"label": "needs_human"},
        "model refused",
    )
    assert result.is_fallback and not Result(0).is_fallback


def test_it_survives_json() -> None:
    result = Result.fallback({"label": "x"}, "no")
    assert from_json(Result, to_json(result)) == result


def test_a_result_of_an_older_run_is_no_fallback() -> None:
    data = to_json(Result(0))
    del data["is_fallback"]
    assert from_json(Result, data) == Result(0)


def test_the_reason_is_required() -> None:
    with pytest.raises(ValueError, match="reason"):
        Result.fallback({}, " ")
