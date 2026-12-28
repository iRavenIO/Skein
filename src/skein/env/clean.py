"""Control characters in the text of others (docs/10 · Control characters).

`clean` makes one line of a text for `Driver.excerpt`. `views` shows the masker where a secret
stands that such a character cuts in two."""

from __future__ import annotations

import re
from collections.abc import Iterator

TURNS = r"\u202a-\u202e\u2066-\u2069"  # the signs that turn the direction of writing
# What `clean` makes one space of: white space, C0, DEL, C1, U+2028, U+2029, the signs that turn
# the direction, and half a surrogate pair. U+200C and U+200D stay: words and emoji need them.
_SPACE = re.compile(rf"[\s\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff{TURNS}]+")
# What a person does not see, or sees only as a gap between lines: the control and format
# characters of Unicode, its line ends and surrogates. A secret is searched for without them.
_NOT_BLANK = (
    r"\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\xad\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891"
    r"\u08e2\u180e\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u206f\ud800-\udfff\ufeff"
    r"\ufff9-\ufffb\U000110bd\U000110cd\U00013430-\U0001343f\U0001bca0-\U0001bca3"
    r"\U0001d173-\U0001d17a\U000e0001\U000e0020-\U000e007f"
)
_UNSEEN = re.compile(rf"[\t\n\r{_NOT_BLANK}]+")
# The same, but tabs and line ends stay: a secret may hold them.
_UNSEEN_BUT_BLANKS = re.compile(f"[{_NOT_BLANK}]+")


def clean(text: str) -> str:
    """The text on one line, without control characters; white space is one space."""
    return _SPACE.sub(" ", text)


def encodable(text: str) -> str:
    """The text with each half of a surrogate pair written as `\\udc80`: a file cannot hold it,
    and a record of a call or a result with it in its message would end the job."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def views(text: str) -> Iterator[tuple[str, list[int]]]:
    """The text without what is unseen, also with its tabs and line ends kept, and the text as
    `clean` shows it, each when it is not the text itself. With each view comes, for each of its
    characters, the place in the text."""
    patterns = [(_UNSEEN, ""), (_SPACE, " ")]
    if "\t" in text or "\n" in text or "\r" in text:
        patterns.insert(1, (_UNSEEN_BUT_BLANKS, ""))
    for pattern, instead in patterns:
        parts: list[str] = []
        places: list[int] = []
        done = 0
        for found in pattern.finditer(text):
            if found[0] == instead:
                continue
            parts += (text[done : found.start()], instead)
            places += range(done, found.start() + len(instead))
            done = found.end()
        if parts:
            places += range(done, len(text))
            yield "".join(parts) + text[done:], places
