"""Notes in a folder."""

import skein_sample  # noqa: F401
from skein import Settings, setting

from lintdemo.contract import Notes


class LocalNotes(Notes):
    class Config(Settings):
        root: str = setting(".", doc="The folder the notes live in.")

    def read(self, key: str) -> str:
        return key
