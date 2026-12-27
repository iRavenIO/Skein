"""The code of a project is compiled from its source, always (docs/05 · The result cache).

Python takes a `.pyc` when the time of the source, in whole seconds, and its size are those the
`.pyc` notes. A file that is edited in the same second and keeps its size would run its old code,
and the cache would keep that result under the hash of the new code. No `.pyc` of a project is
read or written here. Installed packages, also those of a virtual environment inside the
project, keep theirs."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from importlib.abc import MetaPathFinder
from importlib.machinery import ModuleSpec, PathFinder, SourceFileLoader
from pathlib import Path
from types import CodeType, ModuleType

INSTALLED = ("site-packages", "dist-packages")


class SourceLoader(SourceFileLoader):
    """Loads a module from its source and keeps what it compiled."""

    compiled: bytes | None = None

    def get_code(self, fullname: str) -> CodeType:
        path = self.get_filename(fullname)
        self.compiled = self.get_data(path)
        return self.source_to_code(self.compiled, path)

    def changed(self) -> bool:
        try:
            return self.get_data(self.path) != self.compiled
        except OSError:
            return True


def _inside(file: str, root: Path) -> bool:
    """Whether a file is code of the project; an installed package inside it is not."""
    file = os.path.normcase(os.path.realpath(file))
    folder = os.path.join(os.path.normcase(str(root)), "")
    return file.startswith(folder) and not any(
        part in INSTALLED for part in Path(file[len(folder) :]).parts
    )


class _ProjectFinder(MetaPathFinder):
    """Stands before the finder of `sys.path`, asks those behind it, and gives a source file
    of a project its own loader. Zip files and extension modules keep theirs."""

    def __init__(self) -> None:
        self.roots: set[Path] = set()

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        for finder in sys.meta_path[sys.meta_path.index(self) + 1 :]:
            find = getattr(finder, "find_spec", None)
            spec: ModuleSpec | None = find(fullname, path, target) if find else None
            if spec is None:
                continue
            origin = spec.origin
            if (
                type(spec.loader) is SourceFileLoader
                and origin
                and any(_inside(origin, root) for root in self.roots)
            ):
                spec.loader = SourceLoader(fullname, origin)
            return spec
        return None


_FINDER = _ProjectFinder()


def from_source(root: Path) -> None:
    """From now on, the modules under `root` are compiled from their source."""
    _FINDER.roots.add(root)
    if _FINDER not in sys.meta_path:
        at = sys.meta_path.index(PathFinder) if PathFinder in sys.meta_path else 0
        sys.meta_path.insert(at, _FINDER)


def drop_changed(root: Path, keep: str) -> None:
    """In a process that loads a project again: when a module of it has changed, forget all
    that were imported, as one can hold values of another. Names that start with `keep` are
    loaded anew by the caller each time, and stay."""
    loaded = {
        name: module
        for name, module in list(sys.modules.items())
        if not name.startswith(keep)
        and isinstance(loader := getattr(module, "__loader__", None), SourceLoader)
        and _inside(loader.path, root)
    }
    if not any(module.__loader__.changed() for module in loaded.values()):  # type: ignore[union-attr]
        return
    for name, module in loaded.items():
        sys.modules.pop(name, None)
        # A package without `__init__.py` stays loaded, and holds its modules by name.
        parent, _, child = name.rpartition(".")
        above = sys.modules.get(parent)
        if above is not None and vars(above).get(child) is module:
            delattr(above, child)
