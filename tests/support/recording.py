"""A driver that tells its usage and fails when asked to (docs/08 · Call records)."""

from __future__ import annotations

from skein import Driver, capability
from skein.sdk import DriverError


class Asker(Driver):
    """Answers questions."""

    @capability(idempotent=True)
    def ask(self, text: str) -> str:
        """Answer."""
        raise NotImplementedError

    @capability()
    def tell(self, text: str) -> str:
        """Answer through `ask`."""
        raise NotImplementedError


class LiveAsker(Asker):
    """`fail` raises an error, `bug` another exception, `busy` works at the second try."""

    def __init__(self) -> None:
        self.tries = 0

    def ask(self, text: str) -> str:
        self.tries += 1
        self.usage(10, 2, request="r1")
        if "drop" in text:
            self.usage(dropped=["temperature"])
        if "bug" in text:
            raise KeyError(text)
        if "fail" in text:
            raise DriverError("not this", kind="refusal")
        if "busy" in text and self.tries == 1:
            raise DriverError("too many", kind="rate_limit", retry_after_s=0)
        return text.upper()

    def tell(self, text: str) -> str:
        return self.ask(text)
