import base64
from urllib.parse import quote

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
