"""`Driver.excerpt`: a text is masked first and shortened only then (docs/08)."""

import base64
import json
import random
from urllib.parse import quote

import pytest

from skein import Driver
from skein.env.masking import MASK, Masker, shorten
from skein.sdk.settings import Settings, build_settings, setting

SECRET = 'Zq9"/<key> ß\\tail\nsecond-line-of-it'
OTHER = "tail\nsecond-line-of-it-and-more-WXYZ"


class Contract(Driver):
    pass


class Inner(Settings):
    token: str | None = setting(None, secret=True, doc="A token.")


class Implementation(Contract):
    class Config(Settings):
        key: str = setting(secret=True, doc="A key.")
        url: str = setting("https://example.org", doc="Not a secret.")
        inner: Inner


def nested(value: str, depth: int, ascii_only: bool) -> str:
    for _ in range(depth):
        value = json.dumps(value, ensure_ascii=ascii_only)[1:-1]
    return value


def forms(value: str) -> list[str]:
    raw = value.encode()
    texts = [value, quote(value, safe=""), base64.b64encode(raw).decode()]
    texts += [base64.urlsafe_b64encode(raw).decode().rstrip("=")]
    texts += [nested(value, depth, a) for depth in range(1, 5) for a in (True, False)]
    texts += [line for line in value.splitlines() if len(line) >= 8]
    return list(dict.fromkeys(texts))


def own_driver(key: str = SECRET, token: str | None = None) -> Implementation:
    driver = Implementation()
    secrets = {"key": key} | ({} if token is None else {"inner.token": token})
    driver.config = build_settings(Implementation.Config, {}, secrets)
    return driver


def check(driver: Driver, text: str, limit: int, masked: str) -> str:
    """The excerpt is the start of the fully masked text, so it holds nothing more."""
    shown = driver.excerpt(text, limit)
    assert shown == shorten(masked, limit)
    if len(masked) <= limit:
        assert shown == masked
        return shown
    body = shown.removesuffix("...")
    assert shown.endswith("...") and len(body) <= limit and masked.startswith(body)
    assert not (body.endswith("*") and masked[len(body) :].startswith("*"))
    assert not body.endswith("\\")
    return shown


@pytest.mark.parametrize("form", forms(SECRET))
def test_every_form_at_every_place_around_the_limit(form: str) -> None:
    driver, masker, limit = own_driver(), Masker([SECRET]), 30
    for before in range(limit + 4):
        text = "." * before + form + " and the rest of the answer"
        masked = masker.mask(text)
        assert form not in masked
        shown = check(driver, text, limit, masked)
        assert shown.startswith("." * min(before, limit))
        # Nothing of the secret: only dots, the mask, and what stands after it.
        rest = shown.removesuffix("...").lstrip(".")
        assert (
            not rest
            or MASK.startswith(rest[:3])
            and " and the rest of the answer".startswith(rest[3:])
        )


def test_every_limit_on_a_text_of_secrets_and_escapes() -> None:
    driver, masker = own_driver(), Masker([SECRET])
    text = json.dumps({"a": f'x {SECRET} ß\n"q" \\ {SECRET}{SECRET}', "b": "** * é\U0001f600"})
    text = text + json.dumps(json.dumps(text))
    for limit in range(len(text) + 2):
        check(driver, text, limit, masker.mask(text))


@pytest.mark.parametrize(
    "joined", [SECRET + OTHER, SECRET + OTHER[len("tail\nsecond-line-of-it") :]]
)
def test_two_secrets_that_touch_or_overlap(joined: str) -> None:
    driver = own_driver()
    driver.secret(OTHER)
    masker = Masker([SECRET, OTHER])
    for before in range(36):
        text = "." * before + joined + " end"
        shown = check(driver, text, 30, masker.mask(text))
        assert set(shown.removesuffix("...")) <= set(".* end")


def test_a_secret_that_begins_another_is_masked_whole() -> None:
    driver = own_driver("start-of-key")
    driver.secret("start-of-key-and-its-end")
    assert driver.excerpt("a start-of-key-and-its-end b") == "a *** b"


def test_the_settings_in_a_group_and_a_secret_made_later() -> None:
    driver = own_driver("main-key-123", "group-token-456")
    text = "main-key-123 group-token-456 made-token-789 https://example.org"
    assert driver.excerpt(text) == "*** *** made-token-789 https://example.org"
    driver.secret("made-token-789")
    assert driver.excerpt(text) == "*** *** *** https://example.org"


def test_a_driver_without_settings() -> None:
    assert Contract().excerpt("abcdef", 3) == "abc..."
    assert Contract().excerpt("abc", 3) == "abc"
    assert Contract().excerpt("abc", 0) == "..."


@pytest.mark.parametrize("text", [b"bytes", None, 1, ["text"]])
def test_only_a_text_is_taken(text: object) -> None:
    with pytest.raises(TypeError):
        own_driver().excerpt(text)  # type: ignore[arg-type]


def test_a_negative_limit() -> None:
    with pytest.raises(ValueError):
        own_driver().excerpt("text", -1)


def test_a_long_text_is_masked_only_in_part(monkeypatch: pytest.MonkeyPatch) -> None:
    masker, sizes = Masker([SECRET]), []
    places = Masker._places

    def counted(self: Masker, text: str, search: object) -> object:
        sizes.append(len(text))
        return places(self, text, search)  # type: ignore[arg-type]

    monkeypatch.setattr(Masker, "_places", counted)
    text = "answer " * 1_000_000
    assert masker.excerpt(text, 300) == text[:300] + "..."
    assert sizes and sum(sizes) < 10_000


@pytest.mark.parametrize("seed", range(6))
def test_a_part_of_a_long_text_gives_what_the_whole_gives(seed: int) -> None:
    """Secrets, their halves and what JSON writes around them, at every place where a first
    part of the text may end."""
    rng = random.Random(seed)
    secrets = ["abab-abab", 'k\\ey"one', "ß-two\nline-of-two", "\\\\lead-three", "L0ng" * 150]
    masker = Masker(secrets)
    pieces = [form for secret in secrets for form in forms(secret)]
    pieces += [piece[: len(piece) // 2] for piece in pieces]
    pieces += [" ", " " * 400, "\n", '"', '",', "\\", "\\" * 9, "\\u00", "*", "ab", "x" * 90]
    for _ in range(60):
        text = "".join(rng.choice(pieces) for _ in range(rng.randrange(20, 120)))
        masked = masker.mask(text)
        for limit in (0, 1, 7, rng.randrange(400), rng.randrange(2000)):
            assert masker.excerpt(text, limit) == shorten(masked, limit)


def test_long_secrets_shrink_the_text_and_the_part_grows() -> None:
    secret = "S3cret-" * 2000
    masker = Masker([secret])
    text = (secret + " ") * 30 + "end " * 200
    for limit in (0, 50, 119, 120, 300):
        assert masker.excerpt(text, limit) == shorten(masker.mask(text), limit)


def test_a_part_that_ends_in_blanks_reads_a_quotation_mark_as_the_whole_does() -> None:
    masker = Masker(["abcdef", 'cdef"'])
    text = 'abcdef"' + " " * 2000 + "x"
    assert masker.excerpt(text, 20) == shorten(masker.mask(text), 20)


def test_a_driver_inside_another_one_uses_the_outer_methods() -> None:
    outer, inner = own_driver("outer-key-123"), own_driver("inner-key-456")
    inner.hide_with(outer.secret)
    inner.job_excerpt = outer.excerpt
    text = "outer-key-123 inner-key-456"
    assert inner.excerpt(text) == "*** ***"
    assert outer.excerpt(text) == "*** ***"
