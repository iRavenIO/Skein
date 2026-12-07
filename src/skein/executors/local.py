"""Run each step job in a subprocess."""

from skein.executors.base import BaseExecutor


class LocalExecutor(BaseExecutor):
    type_name = "local"
