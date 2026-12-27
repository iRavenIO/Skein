"""Notes in a folder."""

from skein import Settings, setting

from lintdemo.contract import Notes


class LocalNotes(Notes):
    features = frozenset({"tags"})

    class Config(Settings):
        root: str = setting(".", doc="The folder the notes live in.")
        call_retries: int = setting(2, doc="How often a call is tried.")

    def read(self, key: str) -> str:
        return key
