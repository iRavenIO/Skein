"""The drivers of the example. They stand in for a model and a mail server: no network, and the
same answer each time."""

import json
import os

from skein import Driver, capability


class Model(Driver):
    """Answers questions about a text by comparing words."""

    @capability(read_only=True)
    def choose(self, text: str, labels: list[str]) -> str:
        """The label that the text names, or an empty text."""
        return next((label for label in labels if label in text.lower()), "")

    @capability(read_only=True)
    def write(self, question: str, source: str) -> str:
        """The line of the source that has the most words of the question."""
        words = {word.strip("?.,").lower() for word in question.split() if len(word) > 3}
        return max(source.splitlines(), key=lambda line: len(words & set(line.lower().split())))

    @capability(read_only=True)
    def judge(self, answer: str, source: str) -> bool:
        """Whether the answer stands in the source."""
        return answer in source


class Post(Driver):
    """Sends mails and messages and opens issues: one line each in `.runs/outbox.jsonl`."""

    @capability()
    def send(self, kind: str, to: str, subject: str, text: str) -> str:
        """Send one message and give its id."""
        path = self.project_root / ".runs/outbox.jsonl"
        message = {"kind": kind, "to": to, "subject": subject, "text": text, "key": self.once_key}
        line = (json.dumps(message) + "\n").encode()
        file = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        try:
            os.write(file, line)  # one write: several jobs may send at the same time
        finally:
            os.close(file)
        return f"{kind}-{to}"
