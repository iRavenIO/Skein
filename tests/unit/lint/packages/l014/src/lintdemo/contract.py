"""The notes contract."""

from skein import Driver, capability


class Notes(Driver):
    """Notes kept somewhere."""

    @capability()
    def read(self, key: str) -> str:
        """Read a note."""
        raise NotImplementedError
