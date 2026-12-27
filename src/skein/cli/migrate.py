"""`skein migrate`: a project of an older skein gets the forms of today (docs/11).

`flow`: the keyword `FLOW:`, the folder `flows/` and the setting `skein.flows`.
`extension`: flow files get the extension `.skein`.
`with` and `requires` are in `migrate_sublines.py`."""

from __future__ import annotations

import difflib
import io
import os
import re
import subprocess
import tokenize
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

from skein import look
from skein.api.naming import FOLDER, OLD_FOLDER, OLD_SUFFIX
from skein.cli.common import NoProject, absolute, changed
from skein.look.say import done as result
from skein.model.feature import FEATURE_SUFFIX

# Folders that hold no text of the project itself.
FOREIGN = {"node_modules", "__pycache__", "venv", "dist", "build"}
CI_FOLDERS = {".github", ".gitlab", ".circleci"}
# Files that `migrate flow` rewrites: code, settings and documents, never data or results.
WRITTEN = {FEATURE_SUFFIX, OLD_SUFFIX, ".py", ".md", ".toml", ".yaml", ".yml", ".sh", ".lock", ""}
# `FEATURE:` where a line of a flow starts: in the text of a flow, or in a string of Python.
HEADER = re.compile(r"(?m)^([ \t]*)FEATURE:")
IN_STRING = re.compile(r"(?m)(^[ \t]*|^[rbfuRBFU]*(?:\"\"\"|\'\'\'|\"|\')|\\n[ \t]*)FEATURE:")
GHERKIN = re.compile(r"(?ms)^([ \t]*)```gherkin\n.*?^\1```")
COMMAND = re.compile(rf"(\bskein (?:run|check|plan) ){OLD_FOLDER}(?![\w./-])")
SETTING = re.compile(r"(?m)^([ \t]*)features([ \t]*=)")
# The setting that names the old folder without a slash, which the paths of the text do not match.
FOLDER_SETTING = re.compile(rf"""(?m)^([ \t]*flows[ \t]*=[ \t]*["'](?:\./)?){OLD_FOLDER}(?=["'])""")


def project_of(project: str | None) -> tuple[Path, dict[str, str], Path]:
    """The root, the texts of `[skein]`, and the run store. `skein.toml` is read as it is: the
    settings of an older project may not load."""
    root = absolute(project or ".")
    if not (root / "skein.toml").is_file():
        raise NoProject(f"skein: {root}: no skein.toml in this folder")
    try:
        data = tomllib.loads((root / "skein.toml").read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeError) as error:
        raise NoProject(f"skein: {root / 'skein.toml'}: {error}") from None
    skein, store = (
        data[name] if isinstance(data.get(name), dict) else {} for name in ("skein", "store")
    )
    url = str(store.get("url", "file://.runs"))
    return root, {k: v for k, v in skein.items() if isinstance(v, str)}, _in(root, url)


def _in(root: Path, url: str) -> Path:
    return root / url.removeprefix("file://")


def _folder(root: Path, settings: dict[str, str]) -> str:
    """The folder of the flow files, by its setting, else by the name that is there."""
    named = settings.get("flows") or settings.get("features")
    if named:
        return Path(named).as_posix()
    return FOLDER if (root / FOLDER).exists() else OLD_FOLDER


def flow(project: str | None) -> int:
    """Change `FEATURE:` to `FLOW:`, `features/` to `flows/`, and the mentions of them."""
    root, settings, store = project_of(project)
    folder = _folder(root, settings)
    moves = folder == OLD_FOLDER and (root / OLD_FOLDER).is_dir()
    if moves and (root / FOLDER).exists():
        look.failure(
            f"{OLD_FOLDER}/ cannot be renamed: {FOLDER}/ exists",
            "The files of the two folders could write over each other; nothing was changed.",
            "Move the files of one folder into the other, then run the command again.",
        )
        return 2
    tracked = git_files(root)
    files = [f for f in texts_of(root, tracked, store, set()) if f.suffix in WRITTEN]
    path = _paths(root / OLD_FOLDER) if moves else None
    done = [rewrite(file, _flow_words(file, root, path, settings), root) for file in files]
    if moves:
        if tracked is not None and _git(root, "ls-files", "--", OLD_FOLDER):
            subprocess.run(["git", "-C", str(root), "mv", OLD_FOLDER, FOLDER], check=True)
        else:
            (root / OLD_FOLDER).rename(root / FOLDER)
        look.say("ok", f"renamed {OLD_FOLDER}/ to {FOLDER}/")
    elif not any(done):
        result("ok", "nothing to do: the project has the forms of today")
    changed(sum(done) + moves)
    return 0


def _paths(folder: Path) -> re.Pattern[str]:
    """`features/` alone, or before the name of something in it; never a part of a path."""
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*")}
    known = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    known = rf"(?:{known})(?![\w-])|" if known else ""
    return re.compile(rf"(?<![\w./-])((?:\./)?){OLD_FOLDER}/(?={known}\*|[\"'`\s),:;]|$)")


def _flow_words(
    file: Path, root: Path, path: re.Pattern[str] | None, settings: dict[str, str]
) -> Callable[[str], str]:
    def paths(text: str) -> str:
        if path is None:
            return text
        return COMMAND.sub(rf"\1{FOLDER}", path.sub(rf"\1{FOLDER}/", text))

    def change(text: str) -> str:
        if file.suffix in (FEATURE_SUFFIX, OLD_SUFFIX):
            return HEADER.sub(r"\1FLOW:", paths(text), count=1)
        if file.suffix == ".py":
            text = _python(text, lambda part: IN_STRING.sub(r"\1FLOW:", paths(part)))
            joined = rf"(/ *[\"']){OLD_FOLDER}([\"'])"
            return re.sub(joined, rf"\1{FOLDER}\2", text) if path is not None else text
        if file.suffix == ".md":
            text = GHERKIN.sub(lambda m: HEADER.sub(r"\1FLOW:", m[0]), text)
        elif file == root / "skein.toml":
            if "features" in settings:
                text = SETTING.sub(r"\1flows\2", text, count=1)
            if path is not None:
                text = FOLDER_SETTING.sub(rf"\1{FOLDER}", text, count=1)
        return paths(text)

    return change


def extension(project: str | None) -> int:
    """Rename the flow files of a project and the mentions of them in its text files."""
    root, settings, store = project_of(project)
    folder = root / _folder(root, settings)
    old = sorted(folder.rglob(f"*{OLD_SUFFIX}")) if folder.is_dir() else []
    if not old:
        result("ok", "nothing to do: no flow file ends in .feature")
        return 0
    taken = [file for file in old if file.with_suffix(FEATURE_SUFFIX).exists()]
    if taken:
        for file in taken:
            look.failure(
                f"{_shown(file, root)} cannot be renamed: the {FEATURE_SUFFIX} file exists",
                "The new file would write over it; nothing was changed.",
                "Remove one of the two files, then run the command again.",
            )
        return 2
    tracked = git_files(root)
    texts = list(texts_of(root, tracked, store, {OLD_SUFFIX}))
    for file in old:
        new = file.with_suffix(FEATURE_SUFFIX)
        if tracked is not None and _is_tracked(root, file):
            subprocess.run(["git", "-C", str(root), "mv", str(file), str(new)], check=True)
        else:
            file.rename(new)
        look.say("ok", f"renamed {_shown(file, root)} to {new.name}")
    mention = _mention({file.stem for file in old})
    also = [rewrite(text, _extension_words(text, mention), root) for text in texts]
    changed(len(old) + sum(also))
    return 0


def _shown(file: Path, root: Path) -> str:
    return file.relative_to(root).as_posix()


def _mention(stems: set[str]) -> re.Pattern[str]:
    """The name of a renamed file, or `*.feature`, with the old extension."""
    names = "|".join(re.escape(stem) for stem in sorted(stems, key=len, reverse=True))
    return re.compile(rf"(?<![\w.-])({names}|\*){re.escape(OLD_SUFFIX)}(?![\w-]|\.\w)")


def _git(root: Path, *arguments: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(root), *arguments], capture_output=True, text=True)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


def git_files(root: Path) -> list[Path] | None:
    """The files of the project that git does not ignore, or None outside a repository."""
    found = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return None if found is None else [root / name for name in found.split("\0") if name]


def _is_tracked(root: Path, file: Path) -> bool:
    return _git(root, "ls-files", "--error-unmatch", str(file)) is not None


def texts_of(
    root: Path, tracked: list[Path] | None, store: Path, without: set[str]
) -> Iterator[Path]:
    """The project's own files that may name a flow; never the run store."""
    for file in tracked if tracked is not None else _walk(root):
        if file.suffix in without or store in file.parents:
            continue
        if file.is_file() and not file.is_symlink():
            yield file


def _walk(root: Path) -> Iterator[Path]:
    for folder, folders, names in os.walk(root):
        folders[:] = [
            name
            for name in sorted(folders)
            if name in CI_FOLDERS or not (name.startswith(".") or name in FOREIGN)
        ]
        yield from (Path(folder, name) for name in sorted(names))


def _extension_words(file: Path, mention: re.Pattern[str]) -> Callable[[str], str]:
    def change(text: str) -> str:
        return mention.sub(rf"\1{FEATURE_SUFFIX}", text)

    return (lambda text: _python(text, change)) if file.suffix == ".py" else change


def rewrite(file: Path, change: Callable[[str], str], root: Path) -> bool:
    try:
        before = file.read_bytes().decode()
    except (OSError, UnicodeError):
        return False  # not text
    after = change(before)
    if after == before:
        return False
    file.write_bytes(after.encode())
    lines = ", ".join(map(str, _changed(before.splitlines(), after.splitlines())))
    look.say("ok", f"changed {_shown(file, root)}: line {lines}")
    return True


def _changed(before: list[str], after: list[str]) -> list[int]:
    """The numbers of the old lines that are not in the new text."""
    if len(before) == len(after):
        return [n for n, (old, new) in enumerate(zip(before, after, strict=True), 1) if old != new]
    steps = difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    return [n + 1 for kind, start, end, _, _ in steps if kind != "equal" for n in range(start, end)]


def _python(text: str, change: Callable[[str], str]) -> str:
    """Only strings and comments: `plan.feature` in the code is an attribute."""
    return python_parts(text, lambda part, _: change(part))


def python_parts(text: str, change: Callable[[str, int], str]) -> str:
    """The text of a Python file with each string and comment changed; `change` also gets the
    number of the line where it starts."""
    kinds = {tokenize.STRING, tokenize.COMMENT, getattr(tokenize, "FSTRING_MIDDLE", -1)}
    lines = text.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    try:
        tokens = [t for t in tokenize.generate_tokens(io.StringIO(text).readline)]
    except (tokenize.TokenError, SyntaxError):
        return text
    for token in reversed([t for t in tokens if t.type in kinds]):
        begin = starts[token.start[0] - 1] + token.start[1]
        end = starts[token.end[0] - 1] + token.end[1]
        text = text[:begin] + change(text[begin:end], token.start[0]) + text[end:]
    return text
