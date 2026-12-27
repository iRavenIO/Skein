"""`rerun --from` when only a line before the cut uses a driver."""

from pathlib import Path

import pytest

from skein import Skein

SHOP = '''from skein import Driver, Settings, capability, setting


class Shop(Driver):
    """A shop."""

    class Config(Settings):
        token: str = setting(secret=True, doc="The key of the shop.")

    @capability(read_only=True)
    def price(self, item: str) -> float:
        """The price of an item."""
        if item == "nothing":
            raise ValueError("no such item")
        return 4.5
'''
STEPS = '''from skein import Result, given, then


@given("the price of {item}", drivers={"shop": ["price"]}, outputs={"price": float})
def price(ctx, item):
    """The price of an item."""
    return Result(0, outputs={"price": ctx.drivers.shop.price(item)})


@then("say {text}", outputs={"text": str})
def say(ctx, text):
    """Say a text."""
    return Result(0, outputs={"text": str(text)})
'''
TOKEN = "SKEIN_DRIVERS__SHOP__TOKEN"


def shop(root: Path, flow: str) -> Skein:
    (root / "steps").mkdir()
    (root / "steps/shop.py").write_text(STEPS, encoding="utf-8")
    (root / "rerun_shop.py").write_text(SHOP, encoding="utf-8")
    (root / "skein.toml").write_text(
        '[use]\nsteps = ["steps/"]\n[drivers.shop]\nuse = "rerun_shop:Shop"\n', encoding="utf-8"
    )
    (root / "a.skein").write_text(flow, encoding="utf-8")
    return Skein(root)


@pytest.fixture(autouse=True)
def importable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv(TOKEN, "a-shop-token")


def test_the_line_before_the_cut_needs_no_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = "FLOW: a\n  GIVEN the price of tea\n    AS [offer]\n  THEN say {offer.price}\n"
    sk = shop(tmp_path, flow)
    first = sk.run("a.skein")
    assert first.status == "passed", first.explain()
    monkeypatch.delenv(TOKEN)  # the kept line does not call the shop again
    again = Skein(tmp_path).rerun(str(first.id), "4")
    assert again.status == "passed", again.explain()
    assert again.outputs("offer") == {"price": 4.5}
    assert again.outputs("say") == {"text": "4.5"}


def test_a_failed_line_before_the_cut_needs_no_settings(tmp_path: Path) -> None:
    flow = (
        "FLOW: a\n  SCENARIO: Main\n    GIVEN the price of nothing\n"
        "      ON it has [failed]\n        GO and say it [Tell]\n"
        "  SCENARIO: Tell\n    THEN say sorry\n"
    )
    sk = shop(tmp_path, flow)
    first = sk.run("a.skein")
    again = sk.rerun(str(first.id), "7")
    assert (again.status, again.path) == (first.status, first.path), again.explain()
    assert again.outputs("tell.say") == {"text": "sorry"}
    assert "were not resolved" not in again.explain()


def test_a_line_from_the_cut_on_still_needs_its_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = "FLOW: a\n  THEN say hello\n  GIVEN the price of tea\n"
    sk = shop(tmp_path, flow)
    first = sk.run("a.skein")
    assert first.status == "passed", first.explain()
    monkeypatch.delenv(TOKEN)
    again = Skein(tmp_path).rerun(str(first.id), "3")
    assert again.exit_status == 2 and [p.code for p in again.problems] == ["C003"]
