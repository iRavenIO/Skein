"""The secret set and masking of secret values."""

from __future__ import annotations

import base64
import json
import re
import threading
from collections.abc import Iterable, Iterator
from itertools import compress
from json.encoder import encode_basestring, encode_basestring_ascii
from typing import Any, NamedTuple
from urllib.parse import quote

from skein.env.clean import clean, views

MASK = "***"
MIN_SECRET_LENGTH = 4
MIN_LINE_LENGTH = 8
JSON_DEPTH = 4
# From this many forms on, the long ones are found together in one pass over the text.
INDEXED_FROM = 2000
# A secret of more characters is masked as `repr` writes it, but not as `repr` of `repr` or
# of JSON.
DEEP_UP_TO = 10_000
_KEY = 8  # the letters by which that pass knows a form
_START = 4  # and by which another knows the run of a part
GOES_ON = "..."  # ends an excerpt of a text that goes on
OUTPUT_MASKED = "an output contained a secret value; it was replaced with ***"


# The characters that JSON never escapes: a run of them stands unchanged in every JSON form.
_UNCHANGED = re.compile(r"[ !#-\[\]-~]+")
# A run of characters that neither JSON nor `repr` nor `ascii` escapes.
_NEVER_ESCAPED = re.compile(r"[ !#-&(-\[\]-~]+")
# What stands between the texts of a JSON value, beside their quotation marks.
_STRUCTURE = frozenset(" \t\r\n,:{}[]")
# What may stand before a place that begins inside an escape.
_IN_ESCAPE = frozenset("\\u0123456789abcdefABCDEF")
# A `\uXXXX` of which up to three hex digits stand before a place.
_CUT_UNICODE = re.compile(r"\\u[0-9a-fA-F]{0,3}\Z")
# What may follow the quotation mark that closes a text in JSON.
_AFTER_TEXT = re.compile(r"\s*(?:[,:}\]]|\Z)")
# Up to the next character that is not a blank.
_TO_NON_BLANK = re.compile(r"\s*\S")


class _Form(NamedTuple):
    text: str
    body: str  # the text without the backslashes it begins with
    lead: int  # how many those are
    unit: int  # before them, a neighbour in JSON has a multiple of this many
    trail: int  # the backslashes that the next occurrence may share


def _form(text: str, unit: int = 1) -> _Form:
    body = text.lstrip("\\")
    if not body:  # backslashes only
        return _Form(text, text, 0, 1, 0)
    return _Form(text, body, len(text) - len(body), unit, len(body) - len(body.rstrip("\\")))


def _json_forms(value: str, deepest: int = JSON_DEPTH) -> dict[str, int]:
    """The value as it stands in JSON nested 0 to `deepest` deep, each level with
    `ensure_ascii` on or off; at most 14 nested forms differ. With each form, 2 to the power
    of its lowest depth: a backslash beside the secret is at least that many in the text."""
    forms = {value: 1}
    if _UNCHANGED.fullmatch(value):  # as most lines of a key: the one form
        return forms
    level = {value}
    # What `json.dumps` calls for a text. For ASCII without DEL both write the same.
    encoders = [encode_basestring_ascii]
    if not value.isascii() or "\x7f" in value:
        encoders.append(encode_basestring)
    for depth in range(1, deepest + 1):
        level = {encode(text)[1:-1] for text in level for encode in encoders}
        for text in level:
            forms.setdefault(text, 2**depth)
    return forms


def _utf8(value: str) -> bytes | None:
    """The bytes of a text. Bytes that are not UTF-8, as the environment may hold them, come
    back as they were. None for a text with a half of a surrogate pair that stands for none."""
    try:
        return value.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return None


def _reprs(value: str) -> set[str]:
    """What `repr` and `ascii` write between the quotation marks for a text, and `repr` for its
    bytes, where that differs from the text. They escape an apostrophe only when what they write
    also holds a `"`, which may stand beside the text: both ways are here."""
    # With `'"` at its end a text is always written with its apostrophes escaped.
    ending = value + "'\""
    written = [repr(ending)[1:-4], ascii(ending)[1:-4]]
    raw = _utf8(value)
    if raw is not None:
        written.append(repr(raw + b"'\"")[2:-4])
    return {form for one in written for form in (one, one.replace("\\'", "'"))} - {value}


def _escaped_forms(part: str, deep: bool, deepest: int) -> list[_Form]:
    """The forms of a secret or a line of one as `repr` writes it, also in JSON nested up to
    `deepest` deep. With `deep` also as `repr` of `repr`, and of JSON nested once or twice.
    Each of them has a backslash."""
    first = _reprs(part)
    texts = dict.fromkeys(first, 2)  # with each, what one backslash beside it becomes
    if deep:
        for inner, unit in _json_forms(part, 2).items():
            if unit > 1:
                for text in _reprs(inner):
                    texts.setdefault(text, 2 * unit)
        for inner in first:
            for text in _reprs(inner):
                texts.setdefault(text, 4)
    forms: dict[str, int] = {}
    for text, factor in texts.items():
        for form, unit in _json_forms(text, deepest).items():
            forms[form] = min(forms.get(form, unit * factor), unit * factor)
    return [_form(text, unit) for text, unit in forms.items()]


def _pieces(value: str) -> tuple[str, ...]:
    """Texts of which every JSON form of a value holds one, so that one search, or two,
    can rule all those forms out. `""`, which every text holds, when there is no such text."""
    piece = max(_UNCHANGED.findall(value), key=len, default="")
    if piece:
        return (piece,)
    for char in value:
        if ord(char) > 127:  # as it is, or as its `\\uXXXX`
            return (char, json.dumps(char)[2:7])
    return ("",)


class _Runs(NamedTuple):
    """By which runs the parts of the secrets are found before their `repr` forms are made."""

    parts: dict[str, tuple[str, bool]]  # each part: its run, and whether it is `deep`
    holders: dict[str, list[str]]  # each run: the parts that hold it
    keys: dict[str, list[str]]  # with many runs, the long ones by their `_START` first letters
    alone: list[str]  # the runs that are searched one by one


def _runs(parts: dict[str, tuple[str, bool]]) -> _Runs:
    holders: dict[str, list[str]] = {}
    for part, (run, _) in parts.items():
        holders.setdefault(run, []).append(part)
    keys: dict[str, list[str]] = {}
    alone: list[str] = []
    for run in holders:
        if len(holders) > 64 and len(run) >= _START:
            keys.setdefault(run[:_START], []).append(run)
        else:
            alone.append(run)
    return _Runs(parts, holders, keys, alone)


def _side_by_side(text: str) -> int:
    """The most backslashes that stand side by side in a text, found in a few searches."""
    most, too_many = 0, 1
    while "\\" * too_many in text:
        most, too_many = too_many, 2 * too_many
    while too_many - most > 1:
        middle = (most + too_many) // 2
        if "\\" * middle in text:
            most = middle
        else:
            too_many = middle
    return most


def _base64(value: str) -> set[str]:
    """Standard and URL-safe base64 of the UTF-8 bytes, each also without padding."""
    raw = _utf8(value)
    if raw is None:
        return set()
    encoded = (base64.b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode())
    return {form for text in encoded for form in (text, text.rstrip("="))}


def _lines(value: str) -> set[str]:
    """The lines of a secret with newlines that are long enough to look for on their own."""
    if "\n" not in value.strip():
        return set()
    lines = (line.strip() for line in value.splitlines())
    return {line for line in lines if len(line) >= MIN_LINE_LENGTH}


def _other_forms(value: str) -> set[str]:
    """The URL and base64 forms of a secret."""
    raw = _utf8(value)
    return set() if raw is None else {quote(raw, safe=""), *_base64(value)}


def _start(text: str, at: int, form: _Form) -> int | None:
    """Where the place of a form begins whose body is found at `at`, or None if it is no
    place. The backslashes a form begins with are part of the place only if those left
    before them can all belong to a neighbour; if not, they stay."""
    whole, _, lead, unit, _ = form
    if not lead:
        return at
    start = at - lead
    if start < 0 or not text.startswith(whole, start):
        return None
    if unit > 1:
        before = start
        while before >= unit and text.startswith("\\" * unit, before - unit):
            before -= unit
        if before and text[before - 1] == "\\":
            return at
    return start


def _end_of_run(text: str, end: int, step: str) -> int:
    """The end of the copies of `step` that stand one after another from `end` on."""
    copies = 1
    while text.startswith(step * copies, end):
        end += len(step) * copies
        copies *= 2
    while copies > 1:
        copies //= 2
        if text.startswith(step * copies, end):
            end += len(step) * copies
    return end


def _spans(text: str, form: _Form) -> Iterator[tuple[int, int]]:
    """All places of a form in a text, those that overlap included. Places that follow one
    another at the same distance come as one."""
    body, lead = form.body, form.lead
    size = len(body)
    at = text.find(body)
    while at != -1:
        start = _start(text, at, form) if lead else at
        following = text.find(body, at + 1)
        if start is not None:
            end = at + size
            apart = following - at
            if 0 < apart < size:  # the form repeats itself: take the whole run at once
                last = _end_of_run(text, end, body[-apart:])
                if last > end:
                    # Each copy is a place only if its backslashes stand before it too.
                    if not lead or body[:apart].endswith("\\" * lead):
                        end = last
                    following = text.find(body, last - size + 1)
            yield start, end
        at = following


def _index(forms: Iterable[_Form]) -> dict[str, list[tuple[int, _Form]]]:
    """Each form under `_KEY` of its letters, chosen so that few forms share them."""
    table: dict[str, list[tuple[int, _Form]]] = {}
    for form in forms:
        last = len(form.body) - _KEY
        best, offset = len(table.get(form.body[:_KEY], ())), 0
        for at in range(last, 0, -max(1, last // 8)):
            if not best:
                break
            shared = len(table.get(form.body[at : at + _KEY], ()))
            if shared < best:
                best, offset = shared, at
        table.setdefault(form.body[offset : offset + _KEY], []).append((offset, form))
    return table


def _indexed_spans(
    text: str, table: dict[str, list[tuple[int, _Form]]]
) -> Iterator[tuple[int, int]]:
    """All places of all the forms of an index, in one pass over the text."""
    starts = range(len(text) - _KEY + 1)
    keys = map(text.__getitem__, map(slice, starts, range(_KEY, len(text) + 1)))
    for found in compress(starts, map(table.__contains__, keys)):
        for offset, form in table[text[found : found + _KEY]]:
            at = found - offset
            if at >= 0 and text.startswith(form.body, at):
                start = _start(text, at, form)
                if start is not None:
                    yield start, at + len(form.body)


def _repeats(body: str) -> bool:
    """Whether places of a body can follow one another closer than `_KEY` letters, as in a
    run of one letter. `_spans` takes such a run at once; the index would look at each."""
    # Nearly every body is ruled out by its first letter, which would have to come again.
    return body[0] in body[1:_KEY] and any(body.startswith(body[at:]) for at in range(1, _KEY))


def _whole_escape(text: str, start: int) -> int:
    """Where a mask begins that would begin inside an escape of JSON: at the backslashes of
    that escape, so that no half of it is left. At depth d a newline is written with a
    multiple of 2^d backslashes and then 2^(d-1) of its own, a quotation mark with 2^d - 1."""
    if not start or text[start - 1] not in _IN_ESCAPE:  # nearly every place
        return start
    cut = _CUT_UNICODE.search(text, max(0, start - 5), start)
    if cut:
        start = cut.start() + 1
    first = text[start]
    if first not in 'bfnrtu"':
        return start
    before = start
    while before and text[before - 1] == "\\":
        before -= 1
    count = start - before
    if first == '"':
        return start - ((count + 1 & -(count + 1)) - 1)
    return start - (count & -count)


def _outside_marks(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """The place of a form that `repr` wrote, without the quotation marks in it that can open
    or close a text in JSON, and what stands between such texts. Between apostrophes, where
    `repr` puts what it writes, the place stays whole."""
    if text[start - 1 : start] == "'" and text[end : end + 1] == "'":
        yield start, end
        return
    done = start
    at = text.find('"', start, end)
    while at != -1:
        before = at
        while before and text[before - 1] == "\\":
            before -= 1
        if not (at - before) % 2:
            ahead = at
            while ahead and text[ahead - 1] in " \t\r\n":
                ahead -= 1
            opens = not ahead or text[ahead - 1] in "[{,:"
            closes = _AFTER_TEXT.match(text, at + 1) is not None
            if opens or closes:
                left, right = at, at + 1
                while opens and left > done and text[left - 1] in _STRUCTURE:
                    left -= 1
                while closes and right < end and text[right] in _STRUCTURE:
                    right += 1
                if left > done:
                    yield done, left
                done = max(done, right)
        at = text.find('"', at + 1, end)
    if done < end:
        yield done, end


def _replaced(text: str, places: Iterable[tuple[int, int]], stop: int) -> str:
    """The text up to `stop` with `***` at each place that begins before it."""
    parts: list[str] = []
    done = 0
    for begin, end in places:
        if begin >= stop:
            break
        parts += (text[done:begin] if begin > done else "", MASK)
        done = end
    parts.append(text[done:stop])
    return "".join(parts)


def shorten(masked: str, limit: int) -> str:
    """At most `limit` characters of a text that is masked already, and `...` when it goes
    on. The end is never inside a `***` or inside an escape of JSON: what would be cut is
    left out whole, with the asterisks or backslashes that stand beside it."""
    if len(masked) <= limit:
        return masked
    end, before = limit, -1
    while end != before:
        before = end
        if end and masked[end] == "*":
            while end and masked[end - 1] == "*":
                end -= 1
        cut = _CUT_UNICODE.search(masked, max(0, end - 5), end)
        if cut:
            end = cut.start()
        while end and masked[end - 1] == "\\":
            end -= 1
    return masked[:end] + GOES_ON


_Groups = list[tuple[tuple[str, ...], list[_Form]]]
# The last: the `repr` forms that the text may hold.
_Search = tuple[_Groups, _Groups, dict[str, list[tuple[int, _Form]]], int, list[_Form]]


class Masker:
    """Replaces secret values and their encoded forms with `***`.

    Forms of each secret of 4 or more characters: the value; standard, URL-safe and
    unpadded base64 of its UTF-8 bytes; the URL-encoded form; the JSON-escaped forms, for
    JSON nested up to 4 deep. A secret with newlines also masks each of its lines of 8 or
    more characters, as it is and in the same JSON forms, so a multi-line secret printed
    line by line is still found. No line is left out for being a common one.

    The secret and each such line are also found as `repr` writes them, as text and as bytes,
    and as `ascii` does, also in JSON; up to `DEEP_UP_TO` characters also as `repr` of `repr`
    or of JSON. Those forms all have a backslash. They are made when a text may hold them, and
    are not in `forms`.

    Every place of every form is masked, those that overlap as one `***`.
    """

    def __init__(self, secret_values: Iterable[str]) -> None:
        self._lock = threading.Lock()
        self.secrets: list[str] = []  # the values that have forms
        self.forms: list[str] = []
        # Per secret and long line of one, as `(False, text)`: its `_pieces` and its JSON
        # forms. Per secret, as `(True, text)`: its URL and base64 forms.
        self._groups: dict[tuple[bool, str], tuple[tuple[str, ...], list[_Form]]] = {}
        # What `mask` reads: the groups that are searched one by one, those of them that a
        # text without a backslash can hold, the index, and the length of the longest form.
        self._search: _Search = ([], [], {}, 0, [])
        # Each secret and long line of one, with the run of characters that each of its `repr`
        # forms holds. Then those forms, once a text may hold them.
        self._runs = _runs({})
        self._made: dict[tuple[str, bool, int], list[_Form]] = {}
        self._extend(secret_values)

    def add(self, value: str) -> None:
        """One more secret, which a driver made while its step runs (docs/10 · Secrets)."""
        self._extend([value])

    def _extend(self, values: Iterable[str]) -> None:
        with self._lock:
            secrets, forms, groups = dict.fromkeys(self.secrets), set(self.forms), {**self._groups}
            parts = {**self._runs.parts}
            for value in values:
                if len(value) < MIN_SECRET_LENGTH or value in secrets:
                    continue
                secrets[value] = None
                others = _other_forms(value)
                forms |= others
                groups[True, value] = (("",), [_form(other) for other in others])
                deep = len(value) <= DEEP_UP_TO
                for part in (value, *_lines(value)):
                    run = max(_NEVER_ESCAPED.findall(part), key=len, default="")
                    parts[part] = (run, deep or parts.get(part, ("", False))[1])
                    if (False, part) in groups:
                        continue
                    nested = _json_forms(part)
                    forms.update(nested)  # `|=` would copy the set for each line
                    json_forms = [_form(text, unit) for text, unit in nested.items()]
                    groups[False, part] = (_pieces(part), json_forms)
            # New objects: other threads may be masking with the old ones.
            self.secrets = list(secrets)
            self.forms = sorted(forms, key=len, reverse=True)
            self._groups = groups
            self._runs = _runs(parts)  # one object: no thread sees half of the change
            # Each form once, however many secrets write it; of two units, the smaller.
            best: dict[str, _Form] = {}
            for _, group in groups.values():
                for form in group:
                    if form.text not in best or form.unit < best[form.text].unit:
                        best[form.text] = form
            table: dict[str, list[tuple[int, _Form]]] = {}
            if len(best) >= INDEXED_FROM:
                long = [f for f in best.values() if len(f.body) >= _KEY and not _repeats(f.body)]
                table = _index(long)
                for form in long:
                    del best[form.text]
            alone: _Groups = []
            for pieces, group in groups.values():
                if rest := [best.pop(form.text) for form in group if form.text in best]:
                    alone.append((pieces, rest))
            plain: _Groups = [
                (("",), [f for _, group in alone for f in group if "\\" not in f.text])
            ]
            longest = len(self.forms[0]) if self.forms else 0
            self._search = (alone, plain, table, longest, [])

    def to_pass_on(self) -> list[str]:
        """What another process gets to build a masker that hides no less: each secret, its
        long lines, and the URL and base64 texts of it, also of it as written once in JSON.
        No JSON form itself: the other masker makes those, and passed on they multiply."""
        texts: set[str] = set()
        for value in self.secrets:
            once = {json.dumps(value, ensure_ascii=a)[1:-1] for a in (True, False)}
            texts |= {value, *_lines(value)}
            for text in {value, *once}:
                texts |= _other_forms(text)
        return sorted(texts)

    def __bool__(self) -> bool:
        return bool(self.forms)

    def mask(self, text: str) -> str:
        places = self._places(text, self._searching(self._search, [text]))
        return _replaced(text, places, len(text)) if places else text

    def mask_cut(self, text: str) -> str:
        """`mask` for a text that may stop in the middle of a secret: what it ends with, when
        that is how a form of a secret begins, is masked too."""
        whole = text.rstrip("\ufffd")  # a character that was cut in two
        cut = len(whole)
        written = [
            form
            for secret in self.secrets
            for part in (secret, *_lines(secret))
            for form in _reprs(part)
        ]
        for form in [*self.forms, *written]:
            head = form[:MIN_SECRET_LENGTH]
            at = whole.find(head, max(0, len(whole) - len(form) + 1))
            while 0 <= at < cut:
                if form.startswith(whole[at:]):
                    cut = at
                    break
                at = whole.find(head, at + 1)
        if cut == len(whole):
            return self.mask(text)
        # The places of the whole text: a secret may stand where another one begins.
        places = self._places(text, self._searching(self._search, [text]))
        start = min([cut, *(begin for begin, end in places if end > cut)])
        places = [(begin, end) for begin, end in places if end <= start]
        return _replaced(text, [*places, (start, len(text))], len(text))

    def excerpt(self, text: str, limit: int) -> str:
        """`shorten(clean(self.mask(text)), limit)`, without masking much more of a long text
        than it shows. A secret that unseen characters cut in two is masked as well. It masks
        a first part of the text. A place that the part does not hold whole begins less than
        the longest form before its end, so no character of a secret stands unmasked before
        that. Only that is shown; if it is too little, the part grows."""
        search = self._search
        search = self._searching(search, [text, *(view for view, _ in views(text))])
        longest = search[3]
        size = limit + longest + 256
        while size < len(text):
            # The part ends after a character that is not a blank: whether a quotation mark
            # closes a text in JSON is read from the next such character.
            more = _TO_NON_BLANK.match(text, size - 1)
            if more is None or more.end() >= len(text):
                break
            part = text[: more.end()]
            places, stop = self._seen(part, search)
            shown = clean(_replaced(part, places, stop))
            if len(shown) > limit:
                return shorten(shown, limit)
            size = 2 * len(part)
        places = self._seen(text, search)[0]
        return shorten(clean(_replaced(text, places, len(text))), limit)

    def _seen(self, text: str, search: _Search) -> tuple[list[tuple[int, int]], int]:
        """The places in the text and in each of its `views`, and up to where they are all of
        them when the text is only the first part of a longer one."""
        longest = search[3]
        found = self._places(text, search)
        stop = len(text) - longest
        for view, at in views(text):
            found += [(at[begin], at[end - 1] + 1) for begin, end in self._places(view, search)]
            if longest:  # without a secret there is no place to miss
                stop = min(stop, at[len(view) - longest] if len(view) > longest else 0)
        places: list[tuple[int, int]] = []
        for begin, end in sorted(found):
            if places and begin < places[-1][1]:
                places[-1] = (places[-1][0], max(places[-1][1], end))
            else:
                places.append((begin, end))
        return places, stop

    def _searching(self, search: _Search, texts: list[str]) -> _Search:
        """The search with the `repr` forms that the texts may hold."""
        escaped = self._escaped(texts)
        if not escaped:
            return search
        longest = max(search[3], max(len(form.text) for form in escaped))
        return (search[0], search[1], search[2], longest, escaped)

    def _escaped(self, texts: list[str]) -> list[_Form]:
        """The `repr` forms that one of the texts may hold."""
        texts = [text for text in texts if "\\" in text]
        parts, holders, keys, alone = self._runs
        if not texts or not parts:
            return []
        # Each run is looked for once: one by one, or first by how it begins, all of those in
        # one pass over each text.
        found: dict[str, None] = {}
        for run in alone:
            if any(run in text for text in texts):
                found.update(dict.fromkeys(holders[run]))
        for text in texts if keys else ():
            windows = (text[at : at + _START] for at in range(len(text) - _START + 1))
            for key in set(filter(keys.__contains__, windows)):
                for run in keys[key]:
                    if run in text:
                        found.update(dict.fromkeys(holders[run]))
        if not found:
            return []
        # A form in JSON nested d deep has 2^d backslashes side by side, or more.
        most = max(map(_side_by_side, texts))
        deepest = min(JSON_DEPTH, most.bit_length() - 1)
        forms: list[_Form] = []
        for part in found:
            made = (part, parts[part][1], deepest)
            if made not in self._made:
                self._made[made] = _escaped_forms(*made)
            forms += self._made[made]
        return forms

    def _places(self, text: str, search: _Search) -> list[tuple[int, int]]:
        """Where `***` goes: begin and end of each place, in the order of the text."""
        # All places of all forms are found in the text as it came, and those that overlap
        # are masked together.
        groups, plain, table, _, escaped = search
        found: list[tuple[int, int]] = []
        run = ""
        if "\\" not in text:
            groups = plain
        for pieces, forms in groups:
            if pieces[0] in text or (len(pieces) > 1 and pieces[1] in text):
                for form in forms:
                    if form.body in text:
                        # More backslashes side by side than the text has: not there.
                        run = run or "\\" * (_side_by_side(text) + 1)
                        if run not in form.text:
                            found += _spans(text, form)
        if table:
            found += _indexed_spans(text, table)
        found.sort()
        places: list[tuple[int, int]] = []
        start, end = found[0] if found else (0, 0)
        for next_start, next_end in found[1:]:
            if next_start < end:
                if next_end <= end:
                    continue
                more = text[end:next_end]
                # A quotation mark that closes a text in JSON stays, if all that a place
                # adds to another one is that mark and its backslashes.
                if (
                    next_start == start
                    or '"' not in more
                    or more.strip('\\"')
                    or not _AFTER_TEXT.match(text, next_end)
                ):
                    end = next_end
            else:
                places.append((_whole_escape(text, start), end))
                start, end = next_start, next_end
        if found:
            places.append((_whole_escape(text, start), end))
        return self._with_escaped(text, places, escaped) if escaped else places

    def _with_escaped(
        self, text: str, places: list[tuple[int, int]], escaped: list[_Form]
    ) -> list[tuple[int, int]]:
        """The places, and those of the `repr` forms. A place only grows by this."""
        most = _side_by_side(text)
        fitting = [form for form in escaped if "\\" * (most + 1) not in form.text]
        table: dict[str, list[tuple[int, _Form]]] = {}
        if len(fitting) >= INDEXED_FROM:
            long = [f for f in fitting if len(f.body) >= _KEY and not _repeats(f.body)]
            table = _index(long)
            fitting = [f for f in fitting if len(f.body) < _KEY or _repeats(f.body)]
        found = list(_indexed_spans(text, table)) if table else []
        for form in fitting:
            if form.body in text:
                found += _spans(text, form)
        if not found:
            return places
        added = [
            (_whole_escape(text, begin), end)
            for start, stop in found
            for begin, end in _outside_marks(text, start, stop)
        ]
        joined: list[tuple[int, int]] = []
        for begin, end in sorted(places + added):
            if joined and begin < joined[-1][1]:
                joined[-1] = (joined[-1][0], max(joined[-1][1], end))
            else:
                joined.append((begin, end))
        return joined

    def mask_json(self, obj: Any) -> tuple[Any, bool]:
        """Mask every string in a JSON value, keys included. Reports whether anything changed."""
        if isinstance(obj, str):
            masked = self.mask(obj)
            return masked, masked != obj
        if isinstance(obj, list):
            items = [self.mask_json(item) for item in obj]
            return [item for item, _ in items], any(changed for _, changed in items)
        if isinstance(obj, dict):
            changed = False
            result: dict[Any, Any] = {}
            for key, value in obj.items():
                new_key, key_changed = self.mask_json(key) if isinstance(key, str) else (key, False)
                new_value, value_changed = self.mask_json(value)
                result[new_key] = new_value
                changed = changed or key_changed or value_changed
            return result, changed
        return obj, False
