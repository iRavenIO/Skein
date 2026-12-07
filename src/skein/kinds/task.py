"""The task kind: Then lines."""

from skein.kinds.base import BaseKind


class TaskKind(BaseKind):
    name = "task"
    keywords = ("Then",)
