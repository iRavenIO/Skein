"""Compare a package's SKEIN_INTERFACE with the core's (docs/18, R008)."""

from __future__ import annotations

import importlib

from skein.model.feature import Location
from skein.model.interface import INTERFACE
from skein.model.plan import Problem


def top_package(value: str) -> str:
    """The top-level package of an entry point value (`pkg.mod:Name` gives `pkg`)."""
    return value.split(":", 1)[0].split(".", 1)[0].strip()


def interface_problem(package: str) -> Problem | None:
    """`R008` when the package does not declare the core's interface number, else None.

    A package that does not import is not reported here: its loader reports that."""
    try:
        module = importlib.import_module(package)
    except Exception:
        return None
    found = getattr(module, "SKEIN_INTERFACE", None)
    if found == INTERFACE and not isinstance(found, bool):
        return None
    where = Location(str(getattr(module, "__file__", None) or package), 1)
    if found is None:
        return Problem(
            "R008",
            f"package {package!r} does not declare SKEIN_INTERFACE; this core is interface "
            f"{INTERFACE}",
            where,
            f"Add SKEIN_INTERFACE = {INTERFACE} to the top-level __init__.py of {package}, or "
            f"install a version of it written for interface {INTERFACE}.",
        )
    if isinstance(found, int) and not isinstance(found, bool) and found > INTERFACE:
        advice = (
            f"Upgrade skein to a release with interface {found}, or install an older {package}."
        )
    else:
        advice = f"Upgrade {package} to a release for interface {INTERFACE}."
    return Problem(
        "R008",
        f"package {package!r} was written for interface {found}; this core is interface "
        f"{INTERFACE}",
        where,
        advice,
    )
