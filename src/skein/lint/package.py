"""The package rules L001 to L005."""

from __future__ import annotations

import re

from skein.model.interface import INTERFACE
from skein.model.plan import Problem
from skein.registry.package import (
    DRIVERS,
    STEPS,
    Package,
    problem,
)


def l001(package: Package) -> list[Problem]:
    """SKEIN_INTERFACE exists in the top-level __init__.py and equals skein.INTERFACE."""
    if package.module is None:
        return [
            problem(
                "L001",
                "no top-level package found to read SKEIN_INTERFACE from",
                package.toml,
                1,
                "Register an entry point, or list the package under [tool.hatch].",
            )
        ]
    found = getattr(package.module, "SKEIN_INTERFACE", None)
    if found == INTERFACE and not isinstance(found, bool):
        return []
    shown = "missing" if found is None else repr(found)
    return [
        problem(
            "L001",
            f"SKEIN_INTERFACE is {shown}; this core is interface {INTERFACE}",
            package.init_file,
            1,
            f"Write SKEIN_INTERFACE = {INTERFACE} in {package.top}/__init__.py.",
        )
    ]


def l002(package: Package) -> list[Problem]:
    """The major version equals the interface; __version__ equals the pyproject version."""
    found: list[Problem] = []
    major = package.version.split(".", 1)[0]
    if major != str(INTERFACE):
        found.append(
            problem(
                "L002",
                f"the version {package.version!r} in pyproject.toml has major {major!r}, "
                f"not the interface {INTERFACE}",
                package.toml,
                1,
                f"Use a {INTERFACE}.x version.",
            )
        )
    declared = getattr(package.module, "__version__", None) if package.module else None
    if declared != package.version:
        shown = "missing" if declared is None else repr(declared)
        found.append(
            problem(
                "L002",
                f"__version__ is {shown}; pyproject.toml says {package.version!r}",
                package.init_file,
                1,
                f'Write __version__ = "{package.version}" in {package.top}/__init__.py.',
            )
        )
    return found


def l003(package: Package) -> list[Problem]:
    """At least one entry point in skein.steps or skein.drivers, and each one loads."""
    found = list(package.problems)
    if not any(package.entries.values()):
        found.append(
            problem(
                "L003",
                f"the package registers no entry point in {STEPS} or {DRIVERS}",
                package.toml,
                1,
                'Add [project.entry-points."skein.steps"] or '
                '[project.entry-points."skein.drivers"].',
            )
        )
    return found


def _skein_requirement(package: Package) -> str | None:
    for text in package.pyproject.get("project", {}).get("dependencies", []):
        match = re.match(r"\s*skein\s*(?![\w.-])(.*)$", str(text), re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


def l004(package: Package) -> list[Problem]:
    """The skein dependency allows exactly the current interface's major versions."""
    wanted = f"<{INTERFACE + 1}"
    spec = _skein_requirement(package)
    clauses = [c.strip() for c in (spec or "").split(",") if c.strip()]
    upper = [c for c in clauses if re.fullmatch(rf"<\s*{INTERFACE + 1}(\.0)*", c)]
    lower = [c for c in clauses if c.startswith(">=")]
    if upper and lower:
        return []
    shown = "no skein dependency" if spec is None else f"skein{spec}"
    return [
        problem(
            "L004",
            f"the dependency is {shown}; it must allow interface {INTERFACE} and no other",
            package.toml,
            1,
            f'Write "skein>={INTERFACE}.<minor>,{wanted}" in the dependencies.',
        )
    ]


def l005(package: Package) -> list[Problem]:
    """README.md exists and links to the package's wiki pages."""
    readme = package.folder / "README.md"
    if not readme.is_file():
        return [
            problem(
                "L005",
                "README.md is missing",
                readme,
                1,
                "Add a README.md that links to the wiki pages of the package.",
            )
        ]
    if not re.search(r"\]\([^)]*wiki/", readme.read_text(encoding="utf-8")):
        return [
            problem(
                "L005",
                "README.md does not link to the wiki pages",
                readme,
                1,
                "Link each page, for example [files](../../wiki/driver-files.md).",
            )
        ]
    return []


PACKAGE_RULES = (l001, l002, l003, l004, l005)


def check_package(package: Package) -> list[Problem]:
    return [item for rule in PACKAGE_RULES for item in rule(package)]
