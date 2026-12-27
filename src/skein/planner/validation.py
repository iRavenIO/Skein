"""Validate project files and scan step imports without executing them."""

import ast
import glob
import os
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from skein.model.binding import Literal
from skein.model.definitions import StepDef
from skein.model.feature import Location
from skein.model.plan import BoundLine, Problem
from skein.sdk.values import is_uri
from skein.storage.paths import file_value

Globs = dict[str, list[str]]


def resolve_files(
    bound: BoundLine, step: StepDef | None, root: Path, known: Mapping[str, list[str]], found: Globs
) -> BoundLine:
    """Expand the globs of `files` parameters, sorted: a path under the project is relative
    to its root, any other is absolute. `known` is what they stood for when the run started, if
    that was elsewhere; `found` gets what they stand for."""
    params = dict(bound.params)
    for param in step.params if step else ():
        binding = bound.params.get(param.name)
        if param.type != "files" or not isinstance(binding, Literal):
            continue
        values = binding.value if isinstance(binding.value, list) else [binding.value]
        for text in map(str, values):
            found[text] = known[text] if text in known else _glob(text, root)
        params[param.name] = Literal([path for value in values for path in found[str(value)]])
    return replace(bound, params=params)


def _named(path: Path) -> bool:
    """A file, or a link whose target is missing: that is reported, not passed over."""
    return path.is_file() or (path.is_symlink() and not path.exists())


def _glob(pattern: str, root: Path) -> list[str]:
    if is_uri(pattern):
        return [pattern]
    if not Path(pattern).is_absolute() and ".." not in Path(pattern).parts:
        return [str(p.relative_to(root)) for p in sorted(root.glob(pattern)) if _named(p)]
    found = sorted(glob.glob(os.path.abspath(root / pattern), recursive=True))
    return [file_value(path, root)["$file"] for path in found if _named(Path(path))]


def check_step_imports(paths: Sequence[Path]) -> list[Problem]:
    forbidden = {"socket", "subprocess", "requests", "httpx", "urllib"}
    problems: list[Problem] = []
    for path in paths:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeError) as error:
            problems.append(
                Problem(
                    "P025",
                    f"cannot scan step module: {error}",
                    Location(str(path), 1),
                    "Correct the step module before checking it.",
                )
            )
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Import | ast.ImportFrom):
                continue
            names = (
                [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom) and not node.level
                else []
            )
            for name in names:
                if name.split(".")[0] in forbidden:
                    problems.append(
                        Problem(
                            "P025",
                            f"step module imports {name} directly",
                            Location(str(path), node.lineno, node.col_offset + 1),
                            "Move external I/O into a declared driver capability.",
                        )
                    )
    return problems
