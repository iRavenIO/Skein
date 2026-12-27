"""A driver that needs a key."""

from skein import Driver, Settings, capability, setting


class Post(Driver):
    """Sends letters."""

    @capability()
    def send(self, to: str, text: str) -> str:
        """Send one letter."""
        raise NotImplementedError


class LockedImpl(Post):
    class Config(Settings):
        token: str = setting(secret=True, doc="the key of the service")
        sender: str = setting(doc="who the letter is from")

    config: Config

    def send(self, to: str, text: str) -> str:
        return to
