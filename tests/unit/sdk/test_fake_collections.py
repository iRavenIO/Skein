"""A fake builds a dataclass wherever the declared return type holds one: alone, in a list, in a
dict, in an optional, nested (a driver such as `search` returns `list[Passage]`)."""

from dataclasses import dataclass
from typing import Any, cast

from skein import Driver, capability
from skein.sdk.fakes import fake
from skein.testing import contract_suite


@dataclass(frozen=True)
class Hit:
    source: str
    score: float


@dataclass(frozen=True)
class Page:
    hits: list[Hit]
    best: Hit | None = None


class Finder(Driver):
    @capability(read_only=True)
    def many(self, text: str) -> list[Hit]:
        raise NotImplementedError

    @capability(read_only=True)
    def named(self, text: str) -> dict[str, Hit]:
        raise NotImplementedError

    @capability(read_only=True)
    def maybe(self, text: str) -> Hit | None:
        raise NotImplementedError

    @capability(read_only=True)
    def page(self, text: str) -> Page:
        raise NotImplementedError

    @capability(read_only=True)
    def plain(self, text: str) -> list[str]:
        raise NotImplementedError


ANSWERS: dict[str, Any] = {
    "many": [{"source": "a", "score": 1.5}, {"source": "b", "score": 0.5}],
    "named": {"top": {"source": "a", "score": 2.0}},
    "maybe": {"source": "c", "score": 3.0},
    "page": {"hits": [{"source": "a", "score": 1.0}], "best": {"source": "a", "score": 1.0}},
    "plain": ["x", "y"],
}


def test_a_list_of_dataclasses_is_built_from_a_list_of_mappings() -> None:
    finder = cast(Any, fake(Finder, ANSWERS))
    assert finder.many("t") == [Hit("a", 1.5), Hit("b", 0.5)]
    assert all(isinstance(item, Hit) for item in finder.many("t"))


def test_a_dict_an_optional_and_a_nested_dataclass_are_built_too() -> None:
    finder = cast(Any, fake(Finder, ANSWERS))
    assert finder.named("t") == {"top": Hit("a", 2.0)}
    assert finder.maybe("t") == Hit("c", 3.0)
    assert finder.page("t") == Page([Hit("a", 1.0)], Hit("a", 1.0))


def test_a_none_and_a_plain_list_stay_as_they_are() -> None:
    finder = cast(Any, fake(Finder, {**ANSWERS, "maybe": None}))
    assert finder.maybe("t") is None
    assert finder.plain("t") == ["x", "y"]


def test_a_sequence_of_lists_is_built_item_by_item() -> None:
    answers = {"many": {"$sequence": [[{"source": "a", "score": 1.0}], []]}}
    finder = cast(Any, fake(Finder, answers))
    assert finder.many("t") == [Hit("a", 1.0)]
    assert finder.many("t") == []


def test_the_contract_suite_passes_for_such_a_fake() -> None:
    suite = contract_suite(Finder, lambda: fake(Finder, ANSWERS))
    for name in ("test_many", "test_named", "test_maybe", "test_page", "test_plain"):
        getattr(suite(), name)()
