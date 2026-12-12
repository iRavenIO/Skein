"""The notes contract."""

from skein import Driver, capability


class Notes(Driver):
    """Notes kept somewhere."""

    features = frozenset({"tags", "search"})

    @capability(read_only=True)
    def read(self, key: str) -> str:
        """Read a note."""
        raise NotImplementedError
