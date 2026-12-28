import base64
import itertools
import json
import random
from urllib.parse import quote

import pytest

from skein.env import masking
from skein.env.masking import Masker

SECRET = "changeme/value+x"


def test_masks_the_value_and_its_base64_and_url_forms() -> None:
    masker = Masker([SECRET])
    encoded = base64.b64encode(SECRET.encode()).decode()
    text = f"plain {SECRET} b64 {encoded} url {quote(SECRET, safe='')}"
    assert masker.mask(text) == "plain *** b64 *** url ***"


def test_short_values_are_not_masked() -> None:
    masker = Masker(["abc", ""])
    assert not masker
    assert masker.mask("abc abc") == "abc abc"
    assert Masker(["abcd"]).mask("xabcdx") == "x***x"


def test_mask_json_reports_changes() -> None:
    masker = Masker([SECRET])
    value = {"a": [SECRET, 1, None], SECRET: {"b": "safe"}, "n": 2.5}
    masked, changed = masker.mask_json(value)
    assert changed
    assert masked == {"a": ["***", 1, None], "***": {"b": "safe"}, "n": 2.5}
    assert masker.mask_json({"a": ["safe"]}) == ({"a": ["safe"]}, False)


def test_a_secret_with_json_special_characters_is_masked_in_json_text() -> None:
    for secret in ['pa"ss-word', "pa\\ss-word", "line1\nline2"]:
        masker = Masker([secret])
        text = json.dumps({"out": f"token={secret}"}, ensure_ascii=False)
        assert secret not in json.loads(masker.mask(text))["out"]


def test_url_safe_and_unpadded_base64_are_masked() -> None:
    secret = "ab?>cd~~~~"
    raw = secret.encode()
    masker = Masker([secret])
    for form in (
        base64.urlsafe_b64encode(raw).decode(),
        base64.b64encode(raw).decode().rstrip("="),
        base64.urlsafe_b64encode(raw).decode().rstrip("="),
    ):
        assert masker.mask(f"x {form} y") == "x *** y", form


def test_each_long_line_of_a_multi_line_secret_is_masked() -> None:
    secret = "-----BEGIN-----\nabcdefghijklmnop\nshort\n-----END-----\n"
    masker = Masker([secret])
    assert masker.mask("abcdefghijklmnop") == "***"
    assert masker.mask("short") == "short"


def test_a_secret_added_later_is_masked_in_every_form() -> None:
    masker = Masker(["first-secret"])
    mask = masker.mask  # the callers hold the method
    assert not Masker([]) and mask("later/secret") == "later/secret"
    masker.add("later/secret")
    masker.add("abc")  # too short, as for any secret
    encoded = base64.b64encode(b"later/secret").decode()
    assert mask(f"first-secret later/secret {encoded} later%2Fsecret abc") == "*** *** *** *** abc"
    empty = Masker([])
    empty.add("later/secret")
    assert empty


def test_a_longer_secret_added_later_is_replaced_whole() -> None:
    masker = Masker(["ghs_1234"])
    masker.add("ghs_1234567")
    assert masker.mask("ghs_1234567") == "***"


def test_a_secret_is_masked_in_json_that_keeps_its_letters() -> None:
    secret = 'päss"word'
    text = json.dumps({"token": secret}, ensure_ascii=False)
    assert Masker([secret]).mask(text) == '{"token": "***"}'


NESTED = [
    ensure_ascii
    for depth in range(1, 5)
    for ensure_ascii in itertools.product((True, False), repeat=depth)
]
SPECIAL = {
    "quote": 'pa"ss-word',
    "backslash": "pa\\ss-word",
    "letters": "pässwörd",
    "emoji": "pass\U0001f600word",
    "newlines": "first-part\nsecond\n",
    "all": 'pa"s\\\\wörd\U0001f600\ttail',
}


def _nest(text: str, levels: tuple[bool, ...]) -> str:
    for ensure_ascii in levels:
        text = json.dumps({"body": text, "beside": 'keep "é\\ this'}, ensure_ascii=ensure_ascii)
    return text


@pytest.mark.parametrize("secret", SPECIAL.values(), ids=SPECIAL.keys())
@pytest.mark.parametrize("added", [False, True], ids=["given", "added"])
def test_a_secret_is_masked_in_nested_json(secret: str, added: bool) -> None:
    masker = Masker([] if added else [secret])
    if added:
        masker.add(secret)
    for levels in NESTED:
        assert masker.mask(_nest(secret, levels)) == _nest("***", levels), levels


def test_the_number_of_forms_stays_small() -> None:
    plain = "abcDEF123"
    raw = base64.b64encode(plain.encode()).decode()
    assert set(Masker([plain]).forms) == {plain, raw, raw.rstrip("=")}
    # The value, its URL form, four of base64 and 14 of JSON.
    assert len(Masker(['~~~?>"é']).forms) <= 20
    assert not Masker(['a"é'])


def test_nested_forms_are_replaced_longest_first() -> None:
    masker = Masker(["abc\\"])
    assert masker.forms == sorted(masker.forms, key=len, reverse=True)
    assert masker.mask("abc" + "\\" * 8) == "***"


def test_a_backslash_beside_a_secret_keeps_the_json_whole() -> None:
    masker = Masker(["étoile12"])
    assert masker.mask(json.dumps("C:\\étoile12")) == json.dumps("C:\\***")


@pytest.mark.parametrize(
    ("secrets", "value"),
    [
        (["KQXZ\\", "\\WJVV"], "KQXZ\\\\WJVV"),
        (['"KQXZ\\'], '\\"KQXZ\\"KQXZ\\\\'),
        (["\\KQXZ\\"], "\\KQXZ\\\\KQXZ\\"),
    ],
)
def test_secrets_that_touch_are_all_masked(secrets: list[str], value: str) -> None:
    for levels in NESTED:
        masked: str = Masker(secrets).mask(_nest(value, levels))
        for _ in levels:
            masked = json.loads(masked)["body"]
        assert not set("KQXZWJV") & set(masked), (levels, masked)


def test_random_secrets_and_neighbours() -> None:
    chance = random.Random(3)
    pieces = ['"', "\\", "\\\\", "é", "\U0001f600", "\n", "\t", "%41", "/", "\\n"]
    beside = ["", "a", "\\", "\\\\", '"', "\n", "é", " "]
    letters = "KQZXJVW"

    def secret() -> str:
        parts = [
            chance.choice(pieces) if chance.random() < 0.5 else chance.choice(letters) * 2
            for _ in range(chance.randint(2, 6))
        ]
        return "".join([chance.choice(letters) * 2, *parts][chance.randint(0, 1) :])

    for _ in range(1500):
        secrets = [s for s in (secret(), secret()) if len(s) >= 4 and set(s) & set(letters)]
        if not secrets:
            continue
        value = chance.choice(beside)
        for _ in range(3):
            value += chance.choice(secrets) + chance.choice(beside) * chance.randint(0, 2)
        levels = chance.choice(NESTED)
        masked: str = Masker(secrets).mask(_nest(value, levels))
        for _ in levels:
            masked = json.loads(masked)["body"]  # it still parses
        assert not set(letters) & set(masked), (secrets, value, levels, masked)


def test_a_secret_without_ascii_letters_is_masked_however_it_is_written() -> None:
    for secret in ["пароль", "\U0001f600\U0001f601\U0001f602\U0001f603", '""\\\\""']:
        for levels in NESTED:
            assert Masker([secret]).mask(_nest(secret, levels)) == _nest("***", levels)


def _forms_before(value: str) -> set[str]:
    """The forms of a secret as skein 0.11.2 made them."""
    raw = value.encode()
    forms = {value, quote(value, safe=""), json.dumps(value)[1:-1]}
    forms.add(json.dumps(value, ensure_ascii=False)[1:-1])
    for encoded in (base64.b64encode(raw), base64.urlsafe_b64encode(raw)):
        forms |= {encoded.decode(), encoded.decode().rstrip("=")}
    if "\n" in value.strip():
        forms |= {line.strip() for line in value.splitlines() if len(line.strip()) >= 8}
    return forms


@pytest.mark.parametrize(
    "secret",
    [
        'pa"ss\\wörd?>~',
        'first "line" of é\nsecond\\line of the key\n',
        "plain/secret+1",
        'abcdefgh\nabcdefgh"',
    ],
)
def test_what_is_passed_on_hides_all_that_the_forms_of_forms_hid(secret: str) -> None:
    # 0.11.2 gave the tracer all forms, and the tracer made the forms of each of those.
    before = {form for first in _forms_before(secret) for form in _forms_before(first)}
    there = Masker(Masker([secret]).to_pass_on())
    for form in before:
        assert there.mask(f"x {form} y") == "x *** y", form


# A made-up key file of 30 lines, as a cloud service writes one.
KEY_FILE = json.dumps(
    {
        "type": "service_account",
        "project_id": "made-up-project",
        "private_key": "-----BEGIN KEY-----\nTUFERVVQTk9UQUtFWQ==\n-----END KEY-----\n",
        "client_email": "robot@made-up-project.example",
        "note": 'é "quoted" \\ back',
        **{f"extra_{n}": f"made-up-value-{n}" for n in range(23)},
    },
    indent=2,
    ensure_ascii=False,
)
KEY_LINES = [line.strip() for line in KEY_FILE.splitlines() if len(line.strip()) >= 8]


@pytest.mark.parametrize("added", [False, True], ids=["given", "added"])
def test_each_line_of_a_key_file_is_masked_in_nested_json(added: bool) -> None:
    masker = Masker([] if added else [KEY_FILE])
    if added:
        masker.add(KEY_FILE)
    assert len(KEY_FILE.splitlines()) == 30
    for line in KEY_LINES:
        for levels in NESTED:
            assert masker.mask(_nest(line, levels)) == _nest("***", levels), (line, levels)


def test_what_the_lines_of_a_key_file_mask() -> None:
    masker = Masker([KEY_FILE])
    # No line is left out for being common: it is masked wherever it stands.
    assert masker.mask('"type": "service_account",') == "***"
    # Its parts, and lines of under 8 characters, are not secrets.
    harmless = json.dumps({"type": "user_account", "text": "{ } type service_account"})
    assert masker.mask(harmless) == harmless
    assert len(masker.forms) <= 200


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_a_line_is_masked_without_the_blanks_around_it(newline: str) -> None:
    lines = ['first "line" here', '\t "second" \\ line é  \t', "\\third line of it\\"]
    masker = Masker([newline.join(lines)])
    for line in lines:
        for levels in NESTED:
            for text in (line, line.strip(), line + newline):
                masked: str = masker.mask(_nest(text, levels))
                for _ in levels:
                    masked = json.loads(masked)["body"]
                assert masked.strip() == "***", (text, levels)


def test_the_tracer_masks_the_lines_as_the_engine_does() -> None:
    engine = Masker([KEY_FILE])
    there = Masker(engine.to_pass_on())
    assert set(engine.forms) <= set(there.forms)
    for line in KEY_LINES:
        for levels in NESTED:
            assert there.mask(_nest(line, levels)) == _nest("***", levels), (line, levels)
    # No form is passed on to be multiplied: the lines, and two texts of each secret.
    assert len(engine.to_pass_on()) < len(KEY_LINES) + 12


def test_random_lines_of_secrets() -> None:
    chance = random.Random(8)
    pieces = ['"', "\\", "é", "\U0001f600", "\t", " ", "/", "\\n", "\x7f"]
    beside = ["", "a", "\\", '"', "\n", "\t", "é", " "]
    letters = "KQZXJVW"

    def line() -> str:
        parts = [chance.choice(pieces + [c * 2 for c in letters]) for _ in range(6)]
        return chance.choice(letters) * 4 + "".join(parts) + chance.choice(letters) * 4

    for _ in range(600):
        # A line may also begin or end with what JSON escapes.
        lines = [chance.choice(['', '"', "\\"]) + line() + chance.choice(['', '"', "\\"])
                 for _ in range(2)]  # fmt: skip
        value = chance.choice(beside)
        for _ in range(3):
            value += chance.choice(lines) + chance.choice(beside) * chance.randint(0, 2)
        levels = chance.choice(NESTED)
        masked: str = Masker(["\n".join(lines)]).mask(_nest(value, levels))
        try:
            for _ in levels:
                masked = json.loads(masked)["body"]
        except json.JSONDecodeError:
            # Only where a line ends in backslashes: the known limit.
            assert any(one.endswith("\\") for one in lines), (lines, value, levels)
        assert not set(letters) & set(masked), (lines, value, levels, masked)


@pytest.fixture(params=[False, True], ids=["one-by-one", "indexed"])
def either_search(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The test runs with few forms and as with very many, which are searched together."""
    if request.param:
        monkeypatch.setattr(masking, "INDEXED_FROM", 0)


def _joined(text: str, forms: list[str]) -> str:
    """What masking has to give for a text without backslashes and quotation marks: every
    place of every form, found letter by letter, and those that overlap as one `***`."""
    places = sorted(
        (at, at + len(form))
        for form in forms
        for at in range(len(text))
        if text.startswith(form, at)
    )
    parts: list[str] = []
    done, end = 0, 0
    for start, stop in places:
        if start >= end:
            parts += (text[done:start], "***")
        end = max(end, stop)
        done = end
    return "".join([*parts, text[done:]])


@pytest.mark.usefixtures("either_search")
@pytest.mark.parametrize("longest", [8, 14])
def test_random_overlapping_secrets(longest: int) -> None:
    chance = random.Random(9)

    def word(low: int, high: int) -> str:
        return "".join(chance.choice("abc") for _ in range(chance.randint(low, high)))

    for _ in range(600):
        secrets = [word(4, longest) for _ in range(chance.randint(2, 5))]
        text = " ".join(
            word(0, 12)
            + chance.choice(secrets)
            + chance.choice(secrets)[chance.randint(0, longest // 2) :]
            for _ in range(3)
        )
        masker = Masker(secrets)
        assert masker.mask(text) == _joined(text, masker.forms), (secrets, text)


@pytest.mark.usefixtures("either_search")
@pytest.mark.parametrize("ensure_ascii", [True, False])
def test_random_overlapping_secrets_in_nested_json(ensure_ascii: bool) -> None:
    chance = random.Random(10)
    pieces = ["K", "Q", "K", "Q", '"', "\\", "é", "\n", "n"]

    def secret() -> str:
        return "KQ" + "".join(chance.choice(pieces) for _ in range(chance.randint(2, 6)))

    for _ in range(600):
        secrets = [secret() for _ in range(chance.randint(2, 4))]
        value = "x"
        for _ in range(3):
            # Two secrets, the second written over the end of the first where they agree.
            first, second = chance.choice(secrets), chance.choice(secrets)
            over = max(n for n in range(len(second)) if first.endswith(second[:n]))
            value += first + second[over:] + chance.choice(["", "x", "\n", '"', " "])
        levels = chance.choice(NESTED)
        masked: str = Masker(secrets).mask(_nest(value, levels))
        try:
            for _ in levels:
                masked = json.loads(masked)["body"]
        except json.JSONDecodeError:
            # Only where a secret ends in backslashes: the known limit.
            assert any(one.endswith("\\") for one in secrets), (secrets, value, levels)
        assert not set("KQ") & set(masked), (secrets, value, levels, masked)


@pytest.mark.usefixtures("either_search")
@pytest.mark.parametrize(
    ("secrets", "text", "masked"),
    [
        (["abcd", "cdef"], "abcdef", "***"),
        (["QKQK", "one%QQ"], "one%QQKQKQK.", "***."),
        (["abab"], "xababababa.", "x***a."),
        (["aaaa"], "x" + "a" * 999 + "x", "x***x"),
        (["abcd"], "abcdabcd", "******"),
    ],
)
def test_places_that_overlap_are_one_mask(secrets: list[str], text: str, masked: str) -> None:
    assert Masker(secrets).mask(text) == masked


@pytest.mark.usefixtures("either_search")
def test_a_secret_of_backslashes_masks_a_long_run_whole() -> None:
    masker = Masker(["\\" * 4])
    text = "x" + "\\" * 100_001 + "x"
    assert masker.mask(text) == "x***x"


@pytest.mark.usefixtures("either_search")
@pytest.mark.parametrize(
    ("secret", "value"),
    [("nKQZ", "\nKQZ"), ("tKQZ", "\tKQZ"), ("e9KQZ", "éKQZ"), ("00e9KQZ", "éKQZ")],
)
def test_no_half_of_an_escape_is_left(secret: str, value: str) -> None:
    for depth in range(1, 4):
        levels = (True,) * depth
        masked: str = Masker([secret]).mask(_nest(value, levels))
        for _ in levels:
            masked = json.loads(masked)["body"]
        assert not set("KQZ") & set(masked), (depth, masked)


def test_the_mark_that_closes_a_text_stays() -> None:
    masker = Masker(["KQZJ", 'QZJ"'])
    assert masker.mask('{"a": "KQZJ"}') == '{"a": "***"}'
    # Elsewhere it belongs to the secret that ends in it.
    assert masker.mask('KQZJ"x') == "***x"


def _written(secret: str) -> dict[str, str]:
    """A secret in the texts that `repr` and `ascii` write."""
    raw = secret.encode()
    return {
        "repr": repr(secret),
        "bytes": repr(raw),
        "ascii": ascii(secret),
        "KeyError": str(KeyError(secret)),
        "repr of repr": repr(repr(secret)),
        "repr of bytes repr": repr(repr(raw)),
        "JSON in a repr": repr(json.dumps({"key": secret})),
        "JSON with letters in a repr": repr(json.dumps([secret], ensure_ascii=False)),
        "bytes of JSON": repr(json.dumps([secret], ensure_ascii=False).encode()),
    }


@pytest.mark.parametrize(
    "secret",
    [
        'MADE"UP\\KQXZ',
        'MADE"UP\nKQXZ',
        "MADE'UP\\KQXZ",
        "MADE'UP\nKQXZ",
        "MADE\"UP'KQXZ",
        '"MADE\nKQXZ"',
        "MADE é€ KQXZ\x07",
        "MADE\U0001f600KQXZ",
    ],
)
def test_a_secret_is_masked_as_repr_writes_it(secret: str) -> None:
    masker = Masker([secret])
    for name, text in _written(secret).items():
        for shown in (text, json.dumps(text), json.dumps({"log": json.dumps(text)})):
            masked = masker.mask(shown)
            assert "***" in masked and not set("KQXZ") & set(masked), (name, shown, masked)
    assert masker.mask(repr(secret)) in ("'***'", '"***"')


def test_a_line_of_a_long_secret_is_masked_as_repr_writes_it() -> None:
    lines = [f"made-up é \\ line number {n:05d}" for n in range(100)]
    masker = Masker(["\n".join(lines)])
    assert masker.mask(repr(lines[70])) == "'***'"
    assert masker.mask(repr(lines[70].encode())) == "b'***'"
    assert masker.mask(ascii(lines[3])) == "'***'"


def test_the_forms_of_repr_are_made_when_a_text_may_hold_them() -> None:
    masker = Masker(['MADE"UP\nKQXZ'])
    masker.mask("MAD and KQ \\ elsewhere")
    masker.mask("KQXZ without that mark")
    assert not masker._made
    masker.mask("MADE \\ KQXZ")
    assert masker._made


def test_a_quotation_mark_that_ends_a_text_in_json_stays() -> None:
    # Every line is too short to be a secret of its own.
    for secret in ['made\nup-val"', '"made\nup-val']:
        masker = Masker([secret])
        for value in ("made\nup-val", "made\\nup-val"):
            text = json.dumps({"a": value, "b": 1})
            json.loads(masker.mask(text))
    text = json.dumps({"a": "made\nup-val", "b": 1})
    assert Masker(['made\nup-val"']).mask(text) == '{"a": "***", "b": 1}'
    # Marks inside a secret that is a part of JSON itself.
    json.loads(Masker(['x\ny", "other']).mask(json.dumps(["x\ny", "other"])))


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _without_repr(secret: str) -> Masker:
    """A masker without the forms of `repr`, as before they were made."""
    masker = Masker([secret])
    masker._runs = masking._runs({})
    return masker


def test_random_repr_texts_and_json() -> None:
    random_ = random.Random(31)
    letters = ["KQ", "XZ", "WJ", '"', "'", "\\", "\n", "\t", "é", " ", ",", ":", "{", "}"]
    for _ in range(150):
        secret = "KQXZ" + "".join(random_.choice(letters) for _ in range(random_.randint(1, 6)))
        secret = random_.choice(["", '"']) + secret + random_.choice(["", '"'])
        masker = Masker([secret])
        for text in _written(secret).values():
            assert not set("KQXZWJ") & set(masker.mask(text)), (secret, text)
        # Text without the secret: also all of it but its first character.
        parts = [secret[1:], repr(secret[1:]), ascii(secret[1:]), "é", "\\", '"', "\n", "word"]
        for _ in range(5):
            text = " ".join(random_.choice(parts[3:]) for _ in range(4))
            assert masker.mask(text) == text
            cut = secret[1:]
            if cut.startswith("KQ") or secret[0] == "K":
                for alone in (cut, repr(cut), json.dumps([cut])):
                    if secret[0] != '"' and secret not in alone:
                        assert masker.mask(alone) == alone, (secret, alone)
            value = [random_.choice([*parts, secret, repr(secret)]) for _ in range(3)]
            text = json.dumps({"a": value, "b": "".join(value)}, ensure_ascii=_ % 2 == 0)
            if _is_json(_without_repr(secret).mask(text)):
                assert _is_json(masker.mask(text)), (secret, text)


@pytest.mark.parametrize("secret", ["made\udcffKQXZ", "made\ud800KQXZ"], ids=["bytes", "half"])
def test_a_secret_that_is_not_utf8_is_masked(secret: str) -> None:
    masker = Masker([secret])
    for text in (secret, json.dumps(secret), json.dumps(secret, ensure_ascii=False), repr(secret)):
        assert "KQXZ" not in masker.mask(text), text
    there = Masker(json.loads(json.dumps(masker.to_pass_on())))
    assert there.mask(f"x {secret} y") == "x *** y"


def test_bytes_of_a_secret_that_is_not_utf8_are_masked() -> None:
    raw = b"made\xffKQXZ"
    masker = Masker([raw.decode("utf-8", "surrogateescape")])
    assert masker.mask(repr(raw)) == "b'***'"
    assert masker.mask(base64.b64encode(raw).decode()) == "***"
    assert masker.mask(quote(raw, safe="")) == "***"


def test_the_runs_of_the_lines_are_gathered_once(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[int] = []
    gather = masking._runs

    def counted(parts: dict[str, tuple[str, bool]]) -> masking._Runs:
        built.append(1)
        return gather(parts)

    monkeypatch.setattr(masking, "_runs", counted)
    lines = [f"made-up-line-number-{n:04d}" for n in range(100)]
    masker = Masker(["\n".join(lines)])
    assert len(built) == 2  # the empty one, then that of the secret
    for text in ("C:\\temp\\file", repr(lines[7] + "\n")) * 3:
        masker.mask(text)
    masker.mask_json(["C:\\temp", "D:\\temp"])
    assert len(built) == 2
    masker.add("made-up \\ later")
    assert len(built) == 3 and masker.mask(repr("made-up \\ later")) == "'***'"
