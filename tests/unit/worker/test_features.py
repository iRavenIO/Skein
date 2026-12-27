"""Drivers declare their optional features (docs/08 · Features)."""

from typing import ClassVar

import pytest

from skein import Driver, capability
from skein.sdk.fakes import fake
from skein.worker.context import CapabilityProxy


class Chat(Driver):
    """A chat contract with two optional features."""

    features: ClassVar[frozenset[str]] = frozenset({"images", "audio"})

    @capability(read_only=True)
    def ask(self, prompt: str) -> str:
        """Ask."""
        raise NotImplementedError


class TextOnlyChat(Chat):
    features: ClassVar[frozenset[str]] = frozenset()

    def ask(self, prompt: str) -> str:
        return prompt


class Plain(Driver):
    @capability(read_only=True)
    def get(self, key: str) -> str:
        """Get."""
        raise NotImplementedError


def test_a_driver_without_features_has_none() -> None:
    assert Plain.features == frozenset()


def test_a_fake_has_every_feature_of_its_contract() -> None:
    assert fake(Chat, answers={"ask": "hi"}).features == frozenset({"images", "audio"})


def test_the_step_sees_the_features_without_declaring_a_capability() -> None:
    proxy = CapabilityProxy(TextOnlyChat(), ["ask"], "talk")
    assert proxy.features == frozenset()
    assert CapabilityProxy(fake(Chat, answers={"ask": "hi"}), [], "talk").features == {
        "images",
        "audio",
    }


def test_features_are_not_a_way_around_the_declared_capabilities() -> None:
    proxy = CapabilityProxy(TextOnlyChat(), [], "talk")
    with pytest.raises(AttributeError, match="did not declare capability ask"):
        getattr(proxy, "ask")  # noqa: B009
