"""A driver that sends nothing: it only answers, so every output is the same each time."""

from skein import Driver, Settings, capability, setting
from skein.sdk.driver import ProbeRow


class Post(Driver):
    """Sends letters."""

    @capability()
    def send(self, to: str, text: str) -> str:
        """Send one letter."""
        raise NotImplementedError


class PostImpl(Post):
    class Config(Settings):
        sender: str = setting(doc="who the letter is from")
        token: str = setting("none", doc="the key of the service")
        size: int = setting(1, doc="letters in one go")

    config: Config

    def send(self, to: str, text: str) -> str:
        return f"{self.config.sender} to {to}"

    def probe(self) -> list[ProbeRow]:
        if self.config.size == 99:
            raise RuntimeError("the service does not answer")
        return [
            ProbeRow("one by one", True, 0.25, detail="1 letter in one call"),
            ProbeRow("in one go", False, 1.5, "auth", "the key may not do this"),
        ]


class QuietImpl(Post):
    def send(self, to: str, text: str) -> str:
        return ""
