import pytest

from skein.language.references import doc_string_parts
from skein.model.binding import Reference


@pytest.mark.parametrize(
    "text",
    ["", "plain", '{"a": {"b": 1}}', r"\d{4}", "{} { }", "{a b}", "{input}", "{0}", "{{ a }}"],
)
def test_text_stays_text(text: str) -> None:
    assert doc_string_parts(text) == (text,)


def test_references_and_escapes() -> None:
    assert doc_string_parts("a {x.y?} b{input.z}") == (
        "a ",
        Reference("ref", ("x", "y"), True),
        " b",
        Reference("input", ("z",)),
    )
    assert doc_string_parts("{{x}} and {{{x}}}") == ("{x} and {{x}}",)
