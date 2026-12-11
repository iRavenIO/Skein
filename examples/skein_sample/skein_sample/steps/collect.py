from typing import Any

from skein import File, Result, then


@then(
    "collect the changed files of {mr:int}",
    params={"mr": "the merge request number"},
    examples=["THEN collect the changed files of 42"],
    drivers={"gitlab": ["changed_files", "diff"]},
    outputs={"files": list[str], "diff": File},
)
def collect(ctx: Any, mr: int) -> Result:
    """Collect changed paths and the merge request patch."""
    paths = ctx.drivers.gitlab.changed_files(mr)
    patch = ctx.workdir / "diff.patch"
    patch.write_text(ctx.drivers.gitlab.diff(mr))
    return Result(0, outputs={"files": paths, "diff": File(patch)})
