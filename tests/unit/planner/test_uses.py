"""The host of a bound parameter, for `skein uses` (docs/11 · What a project uses)."""

import pytest

from skein.model.binding import Literal, Reference, Template
from skein.planner.uses import _Found, _host, _host_of

CONFIG = Reference("config", ("site", "host"))
INPUT = Reference("input", ("id",))


@pytest.mark.parametrize(
    ("text", "host"),
    [
        ("https://GitLab.example.com/api/v4", "gitlab.example.com"),
        ("https://user:pass@example.com:8443/x?y=1", "example.com"),
        ("example.com", "example.com"),
        ("example.com:443/path", "example.com"),
        ("http://[::1]:8080/", "::1"),
        ("10.0.0.7", "10.0.0.7"),
        ("", None),
        ("two words", None),
        ("https:///path", None),
    ],
)
def test_the_host_of_a_text(text: str, host: str | None) -> None:
    assert _host(text) == host


def test_a_text_without_a_host_is_said() -> None:
    assert _host_of(_Found(), Literal("two words")) == (None, "the text has no host")
    assert _host_of(_Found(), Literal(7)) == (None, "the text has no host")


def test_a_setting_is_listed_and_is_no_unknown() -> None:
    found = _Found()
    assert _host_of(found, CONFIG) == (None, None)
    assert _host_of(found, Template(("https://", CONFIG, "/api/", INPUT))) == (None, None)
    assert found.settings == {"site.host"}


def test_a_host_that_is_written_before_the_first_reference() -> None:
    value = Template(("https://api.example.com/items/", INPUT))
    assert _host_of(_Found(), value) == ("api.example.com", None)


def test_a_host_that_is_built() -> None:
    found = _Found()
    assert _host_of(found, Template(("https://", INPUT, ".example.com/"))) == (
        None,
        "built from an input",
    )
    assert _host_of(found, Template(("https://", CONFIG, ".example.com/"))) == (
        None,
        "built while the flow runs",
    )
    assert _host_of(found, Template(("https://api-", CONFIG, "/"))) == (
        None,
        "built while the flow runs",
    )
    assert _host_of(found, Reference("ref", ("fetch", "text"))) == (
        None,
        "built from the result of a line",
    )
    assert found.settings == set()


def test_a_parameter_that_the_line_does_not_bind() -> None:
    assert _host_of(_Found(), None) == (None, "the step gives it to the driver")
