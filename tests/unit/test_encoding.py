"""A text file is read and written as UTF-8, whatever the locale of the machine."""

import ast
from pathlib import Path

import skein

SOURCES = Path(skein.__file__).parent
NOT_FILES = {"rt.progress.open()"}  # an `open` of the engine's own, which opens no file


def _mode_of(call: ast.Call, position: int) -> str | None:
    """The mode of an `open`, "r" without one, None when it is no constant text."""
    given = [k.value for k in call.keywords if k.arg == "mode"] or call.args[position:][:1]
    if not given:
        return "r"
    node = given[0]
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _needs_encoding(call: ast.Call) -> bool:
    if any(keyword.arg == "encoding" for keyword in call.keywords):
        return False
    function = ast.unparse(call.func)
    name = function.rpartition(".")[2]
    if name == "read_text":
        return not call.args
    if name == "write_text":
        return len(call.args) < 2
    if name == "TextIOWrapper":
        return len(call.args) < 2
    if function in ("open", "io.open", "os.fdopen"):
        mode = _mode_of(call, 1)
        return mode is not None and "b" not in mode
    if name == "open" and function not in ("os.open", "tarfile.open"):
        mode = _mode_of(call, 0)  # of a path; a plugin's `open` gets no constant mode
        known = mode is not None and set(mode) <= set("rwax+t")
        return known and ast.unparse(call) not in NOT_FILES
    return False


def test_every_text_file_is_opened_with_its_encoding() -> None:
    found = [
        f"{path.relative_to(SOURCES)}:{node.lineno}: {ast.unparse(node)}"
        for path in sorted(SOURCES.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and _needs_encoding(node)
    ]
    assert not found, "name the encoding:\n" + "\n".join(found)
