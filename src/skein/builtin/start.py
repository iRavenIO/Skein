"""The start steps of the core: schedules (docs/06 · Schedules). Skein has no clock of its own;
a trigger writer makes a crontab line or the like from them. In a run they always pass."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from skein.sdk.result import Result
from skein.sdk.step import Start


class Every(Start):
    """The flow is meant to run again and again, with this time between two starts."""

    pattern = "every {interval:duration}"
    params = {"interval": "the time between two starts, 1 minute or more"}

    def run(self, ctx: Any, interval: timedelta) -> Result:
        return Result(0)


class EveryDay(Start):
    """The flow is meant to run once a day, in the time zone of the project."""

    pattern = "every day at {time}"
    params = {"time": "the time of the day, from 00:00 to 23:59"}
    rules = {"time": r"required|regex:([01]\d|2[0-3]):[0-5]\d"}

    def run(self, ctx: Any, time: str) -> Result:
        return Result(0)


SHORTEST_S = 60.0
