"""A Python traceback in the lines of a log. For a person its frames are one line: where the
step stopped. The logs keep all of it."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

HEAD = "Traceback (most recent call last):"
FRAME = re.compile(r'(?m)^ {2}File "(.+)", line (\d+), in (.+)$')
MORE = ("    ", "  [Previous line repeated")  # what stands below the first line of a frame
COPY = re.compile(r"/skein-job-[^/]+/project/(.+)$")  # as `worker/remote.py` makes it


class Where(str):
    """The line that stands for the frames of a traceback: it is never folded."""


class Raised(str):
    """The line behind the frames, which names the exception: it is never cut."""


def grouped(lines: Sequence[str]) -> list[str]:
    """The lines, with the head and the frames of each traceback as one text. All else stays as it
    is: nobody surely knows where the message of an exception ends. In the log of an engine that
    is a job each line of a step begins with its name, `<name> | `; the text is without it."""
    found: list[str] = []
    at = 0
    while at < len(lines):
        end, text = at + 1, lines[at]
        before = text.removesuffix(HEAD)
        if before != text and (not before or before.endswith(" | ")):
            frames = [HEAD]
            while end < len(lines) and lines[end].startswith(before):
                line = lines[end].removeprefix(before)
                if not (FRAME.match(line) or (len(frames) > 1 and line.startswith(MORE))):
                    break
                frames.append(line)
                end += 1
            if len(frames) > 1:
                text = "\n".join(frames)
            else:
                end = at + 1
        found.append(text)
        at = end
    return found


def where(text: str, root: Path) -> Where | None:
    """`<file>:<line> in <function>` of a traceback: its last frame in the project, else its last
    frame. None when no frame can be read."""
    frames = FRAME.findall(text)
    if not frames:
        return None
    for file, line, function in reversed(frames):
        path = Path(file)
        if not path.is_absolute() or "site-packages" in path.parts:
            continue
        if copy := COPY.search(path.as_posix()):  # the project of a job that is elsewhere
            return Where(f"{copy.group(1)}:{line} in {function}")
        inside = path.resolve()
        if inside.is_relative_to(root.resolve()):
            shown = inside.relative_to(root.resolve()).as_posix()
            return Where(f"{shown}:{line} in {function}")
    file, line, function = frames[-1]
    return Where(f"{file}:{line} in {function}")
