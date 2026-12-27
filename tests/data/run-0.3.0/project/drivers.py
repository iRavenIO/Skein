from skein import Driver, capability


class Model(Driver):
    """A model that answers a question."""

    @capability(idempotent=True)
    def ask(self, question: str) -> str:
        """Answer a question."""
        raise NotImplementedError
