from collections.abc import Callable
from typing import Any

import pytest

from skein import Driver, capability
from skein.sdk.driver import DriverError
from skein.sdk.retry import call_with_retry
from skein.testing.driver import CollectedLog


def failing(*errors: Exception) -> Callable[[], str]:
    left = list(errors)

    def call() -> str:
        if left:
            raise left.pop(0)
        return "yes"

    return call


def run(fn: Callable[[], str], **options: Any) -> tuple[str, list[float]]:
    waits: list[float] = []
    given = {"attempts": 3, "max_wait_s": 60.0, "log": None, "rand": lambda: 1.0, **options}
    return call_with_retry(fn, sleep=waits.append, **given), waits


def busy(**options: Any) -> DriverError:
    return DriverError("busy", kind="unavailable", **options)


def test_the_wait_doubles_from_one_second() -> None:
    assert run(failing(busy(), busy())) == ("yes", [1.0, 2.0])


def test_the_wait_is_random_up_to_the_backoff() -> None:
    assert run(failing(busy(), busy()), rand=lambda: 0.5) == ("yes", [0.5, 1.0])


def test_the_wait_is_capped() -> None:
    assert run(failing(*[busy()] * 4), attempts=5, max_wait_s=3.0)[1] == [1.0, 2.0, 3.0, 3.0]


@pytest.mark.parametrize(("asked", "waited"), [(7.0, 7.0), (900.0, 60.0), (0.0, 0.0)])
def test_the_wait_the_provider_asked_for(asked: float, waited: float) -> None:
    assert run(failing(busy(retry_after_s=asked)))[1] == [waited]


def test_the_last_error_is_raised_when_the_attempts_are_used_up() -> None:
    with pytest.raises(DriverError, match="busy"):
        run(failing(busy(), busy(), busy()))
    with pytest.raises(DriverError, match="busy"):
        run(failing(busy()), attempts=1)


@pytest.mark.parametrize("kind", ["auth", "invalid_request", "refusal"])
def test_another_kind_is_raised_at_once(kind: str) -> None:
    waits: list[float] = []
    with pytest.raises(DriverError):
        call_with_retry(
            failing(DriverError("no", kind=kind)),
            attempts=3,
            max_wait_s=1,
            log=None,
            sleep=waits.append,
        )
    assert waits == []


def test_an_error_marked_not_retryable_and_any_other_exception_are_raised_at_once() -> None:
    with pytest.raises(DriverError):
        run(failing(busy(retryable=False)))
    with pytest.raises(KeyError):
        run(failing(KeyError("x")))


def test_each_retry_is_logged_and_reported() -> None:
    log, seen = CollectedLog("model"), []
    run(failing(busy(), busy()), log=log, on_retry=lambda e, n, w: seen.append((e.kind, n, w)))
    assert seen == [("unavailable", 1, 1.0), ("unavailable", 2, 2.0)]
    assert [r["level"] for r in log.records] == ["warning", "warning"]
    assert log.records[1]["fields"] == {"kind": "unavailable", "attempt": 2, "wait_s": 2.0}


class Flaky(Driver):
    def __init__(self) -> None:
        self.asked = self.checked = 0

    def precheck(self, capability: str, params: dict[str, Any]) -> None:
        self.checked += 1

    @capability(idempotent=True)
    def ask(self) -> int:
        """Fail once."""
        self.asked += 1
        if self.asked == 1:
            raise busy(retry_after_s=0)
        return self.asked

    @capability()
    def send(self) -> int:
        """Fail once; not safe to repeat."""
        return self.ask.__wrapped__(self)  # type: ignore[attr-defined, no-any-return]


def test_only_an_idempotent_capability_is_called_again() -> None:
    driver = Flaky()
    driver.call_retries = 3
    assert driver.ask() == 2 and driver.checked == 1
    other = Flaky()
    other.call_retries = 3
    with pytest.raises(DriverError):
        other.send()


def test_outside_a_run_a_call_is_made_once() -> None:
    with pytest.raises(DriverError):
        Flaky().ask()


class Nested(Driver):
    """A capability that calls another one of its driver."""

    tries = 0

    @capability(idempotent=True)
    def inner(self) -> str:
        """Fails always."""
        self.tries += 1
        raise busy(retry_after_s=0.0)

    @capability(idempotent=True)
    def outer(self) -> str:
        """Is tried again as a whole."""
        return self.inner()

    @capability()
    def once(self) -> str:
        """Is not tried again, but what it calls is."""
        return self.inner()


@pytest.mark.parametrize("name", ["inner", "outer", "once"])
def test_a_call_inside_a_call_does_not_multiply_the_tries(name: str) -> None:
    driver = Nested()
    driver.call_retries = 3
    with pytest.raises(DriverError):
        getattr(driver, name)()
    assert driver.tries == 3
