"""Run step jobs in-process, for tests."""

from skein.executors.base import BaseExecutor


class InlineExecutor(BaseExecutor):
    type_name = "inline"
