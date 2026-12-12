"""Notes in a folder."""

from skein import Settings, setting

from lintdemo.contract import Notes


class LocalNotes(Notes):
    features = frozenset({"tags", "colours"})

    class Config(Settings):
        root: str = setting(".", doc="The folder the notes live in.")

    def read(self, key: str) -> str:
        return key
