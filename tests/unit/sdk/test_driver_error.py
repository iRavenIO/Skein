from typing import Any

import pytest

import skein
import skein.sdk
from skein.sdk.driver import KINDS, RETRYABLE_KINDS, DriverError, ModelRefusal


@pytest.mark.parametrize(
    ("given", "kind", "retryable"),
    [
        ({}, "unavailable", True),
        ({"retryable": False}, "invalid_request", False),
        ({"retryable": True}, "unavailable", True),
        *[({"kind": kind}, kind, kind in RETRYABLE_KINDS) for kind in KINDS],
        ({"kind": "auth", "retryable": True}, "auth", True),
        ({"kind": "rate_limit", "retryable": False}, "rate_limit", False),
    ],
)
def test_kind_and_retryable(given: dict[str, Any], kind: str, retryable: bool) -> None:
    error = DriverError("no", **given)
    assert (error.kind, error.retryable, error.message) == (kind, retryable, "no")
    assert error.retry_after_s is None


def test_retryable_stays_the_second_argument() -> None:
    assert DriverError("no", False).kind == "invalid_request"


def test_an_unknown_kind() -> None:
    with pytest.raises(ValueError, match="slow"):
        DriverError("no", kind="slow")


def test_retry_after() -> None:
    assert DriverError("later", kind="rate_limit", retry_after_s=2.5).retry_after_s == 2.5


def test_a_refusal() -> None:
    error = ModelRefusal("I will not")
    assert isinstance(error, DriverError)
    assert (error.kind, error.retryable) == ("refusal", False)
    assert skein.ModelRefusal is skein.sdk.ModelRefusal is ModelRefusal


def test_not_found_is_a_kind_that_is_not_tried_again() -> None:
    error = DriverError("no such issue", kind="not_found")
    assert (error.kind, error.retryable) == ("not_found", False)
    failed = skein.Result(1, reason="not_found", driver_error=True)
    assert failed.reason == "not_found"


def test_invalid_is_no_kind() -> None:
    with pytest.raises(ValueError, match="invalid_request"):
        DriverError("no", kind="invalid")


def test_data() -> None:
    given = {"sent": False}
    error = DriverError("no connection", kind="unavailable", data=given)
    given["sent"] = True
    assert error.data == {"sent": False}
    assert DriverError("no").data == {} and ModelRefusal("no").data == {}


def test_a_subclass_may_set_its_own_data() -> None:
    """A driver package written before `data` was in the core does this."""

    class ApiError(DriverError):
        def __init__(self, message: str, data: dict[str, Any]) -> None:
            super().__init__(message, kind="timeout")
            self.data = data

    assert ApiError("no", {"status": 504}).data == {"status": 504}
