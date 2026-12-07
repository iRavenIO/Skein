from typing import Any

from skein import Result, when


@when("a merge request is opened in {repo}")
def merge_request_opened(ctx: Any, repo: str, event: str = "", project: str = "") -> Result:
    """Match a pipeline for a newly opened merge request."""
    if event != "merge_request_event" or project != repo:
        return Result.skip(f"event {event!r} in {project!r}")
    return Result(0)
