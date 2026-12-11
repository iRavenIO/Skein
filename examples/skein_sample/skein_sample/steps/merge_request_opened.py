from typing import Any

from skein import Result, start


@start(
    "a merge request is opened in {repo}",
    params={"repo": "the repository path, for example group/app"},
    examples=["START a merge request is opened in group/app"],
)
def merge_request_opened(ctx: Any, repo: str, event: str = "", project: str = "") -> Result:
    """Match a pipeline for a newly opened merge request."""
    if event != "merge_request_event" or project != repo:
        return Result.skip(f"event {event!r} in {project!r}")
    return Result(0)
