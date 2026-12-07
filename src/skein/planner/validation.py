"""Validate project files and scan step imports without executing them."""

import ast
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from skein.model.binding import Literal
from skein.model.definitions import StepDef
from skein.model.feature import Location
from skein.model.plan import BoundLine, Problem


def resolve_files(
    bound: BoundLine, step: StepDef | None, root: Path
) -> tuple[BoundLine, list[Problem]]:
    problems: list[Problem] = []
    params = dict(bound.params)
    root = root.resolve()
    for param in step.params if step else ():
        binding = bound.params.get(param.name)
        if param.type not in ("file", "files") or not isinstance(binding, Literal):
            continue
        values = binding.value if isinstance(binding.value, list) else [binding.value]
        expanded: list[str] = []
        for value in values:
            path = Path(str(value))
            resolved = (root / path).resolve()
            matches = (
                sorted(root.glob(str(path)))
                if param.type == "files"
                and not path.is_absolute()
                and resolved.is_relative_to(root)
                else [resolved]
            )
            if not resolved.is_relative_to(root) or any(
                not match.resolve().is_relative_to(root) for match in matches
            ):
                problems.append(
                    Problem(
                        "P024",
                        f"parameter {param.name}: file path leaves the project root",
                        bound.line.location,
                        "Use a path inside the project root.",
                    )
                )
                continue
            expanded.extend(str(match.relative_to(root)) for match in matches if match.is_file())
        if param.type == "files":
            params[param.name] = Literal(expanded)
    return replace(bound, params=params), problems


def check_step_imports(paths: Sequence[Path]) -> list[Problem]:
    forbidden = {"socket", "subprocess", "requests", "httpx", "urllib"}
    problems: list[Problem] = []
    for path in paths:
        try:
            tree = ast.parse(path.read_text(), filename=str(path))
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
