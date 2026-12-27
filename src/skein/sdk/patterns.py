"""Compile step patterns and convert parameter types."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import get_args, get_origin

from skein.language.keywords import DURATION_UNITS, parse_duration
from skein.language.references import PLACEHOLDER_RE, check_references, split_literal_and_refs
from skein.model.binding import Reference, Template
from skein.model.definitions import ParamDef
from skein.sdk.step import File
from skein.sdk.values import Chunk, Folder, Rows, Slice

RawArg = str | Reference | Template
TYPES = frozenset(
    {
        "str",
        "int",
        "float",
        "duration",
        "list",
        "file",
        "files",
        "folder",
        "json",
        "any",
        "rows",
        "slice",
        "chunk",
    }
)
VALUE_PARAMS = {"folder": Folder, "rows": Rows, "slice": Slice, "chunk": Chunk}
_PARAM = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::([a-z]+))?\}")
_NUMBER = {
    "int": r"[+-]?\d+",
    "float": r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",
    "duration": rf"\d+(?:\.\d+)? *(?:{DURATION_UNITS})",
}


def _spaces(text: str) -> str:
    return re.sub(r" +", " ", text.strip(" "))


def _fixed(text: str, first: bool) -> str:
    if first and text:
        return "(?i:" + re.escape(text[0]) + ")" + re.escape(text[1:])
    return re.escape(text)


@dataclass(frozen=True)
class CompiledPattern:
    params: tuple[ParamDef, ...]
    _raw: re.Pattern[str]
    _typed: re.Pattern[str]

    def match(self, text: str) -> dict[str, RawArg] | None:
        if "\x00" in text or check_references(text):
            return None
        sentence, refs = split_literal_and_refs(_spaces(text))
        matched = self._typed.fullmatch(sentence) or self._raw.fullmatch(sentence)
        if matched is None:
            return None
        arguments = {p.name: _argument(matched.group(p.name), refs) for p in self.params}
        if any(
            isinstance(arguments[p.name], Template) and p.type not in ("str", "any")
            for p in self.params
        ):
            return None
        return arguments


def _argument(raw: str, refs: list[Reference]) -> RawArg:
    whole = PLACEHOLDER_RE.fullmatch(raw)
    if whole:
        return refs[int(whole.group(1))]
    parts: list[str | Reference] = []
    end = 0
    for match in PLACEHOLDER_RE.finditer(raw):
        if match.start() > end:
            parts.append(raw[end : match.start()])
        parts.append(refs[int(match.group(1))])
        end = match.end()
    if not parts:
        return raw
    if end < len(raw):
        parts.append(raw[end:])
    return Template(tuple(parts))


def compile_pattern(pattern: str) -> CompiledPattern:
    pattern = _spaces(pattern)
    if not pattern or "\x00" in pattern:
        raise ValueError("write a nonempty step pattern")
    params: list[ParamDef] = []
    raw_parts: list[str] = []
    typed_parts: list[str] = []
    end = 0
    for match in _PARAM.finditer(pattern):
        fixed = pattern[end : match.start()]
        if "{" in fixed or "}" in fixed:
            raise ValueError("write parameters as {name} or {name:type}")
        if params and not fixed:
            raise ValueError("separate parameters with fixed text")
        name, type_name = match.group(1), match.group(2) or "str"
        if type_name not in TYPES:
            raise ValueError(f"unknown parameter type {type_name}")
        if any(p.name == name for p in params):
            raise ValueError(f"duplicate parameter {name}")
        params.append(ParamDef(name, type_name))
        literal = _fixed(fixed, end == 0)
        raw_parts.extend((literal, f"(?P<{name}>.+?)"))
        capture = _NUMBER.get(type_name, ".+?")
        if type_name in _NUMBER:
            capture = f"(?:{PLACEHOLDER_RE.pattern}|{capture})"
        typed_parts.extend((literal, f"(?P<{name}>{capture})"))
        end = match.end()
    tail = pattern[end:]
    if "{" in tail or "}" in tail:
        raise ValueError("write parameters as {name} or {name:type}")
    literal = _fixed(tail, end == 0)
    raw_parts.append(literal)
    typed_parts.append(literal)
    return CompiledPattern(
        tuple(params), re.compile("".join(raw_parts)), re.compile("".join(typed_parts))
    )


def convert_literal(raw: str, type_name: str) -> object:
    if type_name not in TYPES:
        raise ValueError(f"unknown parameter type {type_name}")
    if type_name in ("str", "any"):
        return raw
    if type_name in ("int", "float"):
        if not re.fullmatch(_NUMBER[type_name], raw.strip()):
            raise ValueError(f"{raw!r} is not a {type_name}")
        value = int(raw) if type_name == "int" else float(raw)
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("write a finite number")
        return value
    if type_name == "duration":
        try:
            duration = parse_duration(raw)
        except OverflowError as error:
            raise ValueError("duration is too large") from error
        if duration is None:
            raise ValueError(f"{raw!r} is not a duration; use ms, s, min, h or d")
        return duration
    if type_name == "list":
        return [item.strip() for item in raw.split(",")]
    if type_name in ("file", "files", "folder"):
        if not raw or "\x00" in raw:
            raise ValueError("write a nonempty path or glob")
        return File(raw) if type_name == "file" else raw
    raise ValueError(f"{type_name} parameters accept only a reference")


def accepts(type_name: str, python_type: type) -> bool:
    if type_name not in TYPES:
        raise ValueError(f"unknown parameter type {type_name}")
    if type_name in ("str", "json", "any"):
        return True
    if type_name in ("int", "float"):
        return issubclass(python_type, (int, float)) and not issubclass(python_type, bool)
    if type_name in VALUE_PARAMS:
        return issubclass(python_type, VALUE_PARAMS[type_name])
    expected = {"duration": timedelta, "list": list, "file": File, "files": list}
    return issubclass(python_type, expected[type_name])


def output_type_name(annotation: object) -> str:
    if isinstance(annotation, str):
        return annotation
    origin = get_origin(annotation)
    if origin is list:
        args = get_args(annotation)
        return "list[" + output_type_name(args[0]) + "]" if args else "list"
    if origin is dict:
        return "dict"
    names = {
        str: "str",
        int: "int",
        float: "float",
        bool: "bool",
        list: "list",
        dict: "dict",
        object: "any",
        File: "File",
        Folder: "Folder",
        Rows: "Rows",
    }
    if annotation not in names:
        raise TypeError(f"unsupported output type {annotation!r}")
    return names[annotation]
