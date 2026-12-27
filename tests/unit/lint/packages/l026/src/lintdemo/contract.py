"""The notes contract."""

import yaml  # noqa: F401
from skein import Driver, capability


class Notes(Driver):
    """Notes kept somewhere."""

    @capability(read_only=True)
    def read(self, key: str) -> str:
        """Read a note."""
        raise NotImplementedError
