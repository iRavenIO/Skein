"""Notes in a folder."""

from skein import Settings, setting

from lintdemo.contract import Notes


class LocalNotes(Notes):
    class Config(Settings):
        root: str = setting(".")

    def read(self, key: str) -> str:
        return key
