from typing import Any

import yaml

from skein import File, Result, then


@then(
    "list the checks in {f:file}",
    params={"f": "the YAML file that lists the checks"},
    examples=["Then list the checks in checks.yaml"],
    outputs={"checks": list[str]},
)
def list_checks(ctx: Any, f: File) -> Result:
    """Read a YAML list of checks."""
    checks = yaml.safe_load(f.read_text())
    if not isinstance(checks, list) or any(not isinstance(check, str) for check in checks):
        return Result.fail("the checks file must contain a list of strings")
    return Result(0, outputs={"checks": checks})
