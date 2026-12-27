"""The package rules L001 to L005."""

from __future__ import annotations

import re

from skein.model.interface import FIRST_CORE, INTERFACE, NEXT_CORE
from skein.model.plan import Problem
from skein.registry.package import GROUPS, Package, problem

WANTED = f">={'.'.join(map(str, FIRST_CORE))},<{NEXT_CORE}"  # the versions of the core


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
    hint = f"Write SKEIN_INTERFACE = {INTERFACE} in {package.top}/__init__.py."
    if found == 0 and not isinstance(found, bool):
        hint = (
            f'{hint} Take "skein-core{WANTED}" in the dependencies, change what docs/18 lists '
            f'under "From interface 0 to 1", and run the tests of the package.'
        )
    return [
        problem(
            "L001",
            f"SKEIN_INTERFACE is {shown}; this core is interface {INTERFACE}",
            package.init_file,
            1,
            hint,
        )
    ]


def l002(package: Package) -> list[Problem]:
    """__version__ equals the version in pyproject.toml. The number itself is the package's own."""
    declared = getattr(package.module, "__version__", None) if package.module else None
    if declared == package.version:
        return []
    shown = "missing" if declared is None else repr(declared)
    return [
        problem(
            "L002",
            f"__version__ is {shown}; pyproject.toml says {package.version!r}",
            package.init_file,
            1,
            f'Write __version__ = "{package.version}" in {package.top}/__init__.py.',
        )
    ]


def l003(package: Package) -> list[Problem]:
    """At least one entry point in one of `GROUPS`, and each one loads. A library
    (`[tool.skein] library = true`) has none."""
    found = list(package.problems)
    registers = any(package.entries.values())
    if package.library and registers:
        found.append(
            problem(
                "L003",
                "the package says it is a library, and it registers an entry point",
                package.toml,
                1,
                "Remove `library = true` under [tool.skein], or the entry points.",
            )
        )
    elif not package.library and not registers:
        found.append(
            problem(
                "L003",
                f"the package registers no entry point in {', '.join(GROUPS[:-1])} or {GROUPS[-1]}",
                package.toml,
                1,
                'Add [project.entry-points."skein.steps"], or the table of another of these '
                "groups. A package with only shared code for "
                "others says `library = true` under [tool.skein].",
            )
        )
    return found


def _skein_requirement(package: Package) -> str | None:
    for text in package.pyproject.get("project", {}).get("dependencies", []):
        match = re.match(r"\s*skein-core\s*(?![\w.-])(.*)$", str(text), re.IGNORECASE)
        if match:
            return re.sub(r"^\[[^\]]*\]\s*", "", match.group(1).strip())  # without extras
    return None


def _bounds(spec: str, sign: str) -> list[tuple[int, ...]]:
    """The versions that stand after `sign` in a dependency, as numbers without zeros at the end."""
    texts = re.findall(rf"(?:^|,)\s*{sign}\s*(\d+(?:\.\d+)*)\s*(?=,|$)", spec)
    return [tuple(int(part) for part in re.sub(r"(\.0+)+$", "", text).split(".")) for text in texts]


def l004(package: Package) -> list[Problem]:
    """The skein dependency allows only versions of the core with the current interface."""
    spec = _skein_requirement(package)
    lower, upper = _bounds(spec or "", ">="), _bounds(spec or "", "<")
    if any(one >= FIRST_CORE for one in lower) and any(one <= (NEXT_CORE,) for one in upper):
        return []
    shown = "no skein-core dependency" if spec is None else f"skein-core{spec}"
    return [
        problem(
            "L004",
            f"the dependency is {shown}; it must allow interface {INTERFACE} and no other",
            package.toml,
            1,
            f'Write "skein-core{WANTED}" in the dependencies.',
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
