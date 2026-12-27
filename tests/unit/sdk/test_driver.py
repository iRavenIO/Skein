import json
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from skein import Driver, Result, capability
from skein.sdk.driver import DriverError, DriverStore
from skein.sdk.fakes import fake


@dataclass
class Answer:
    value: int


class Contract(Driver):
    env = ["SERVICE_URL"]

    @capability(read_only=True)
    def read(self, key: str) -> Answer:
        raise NotImplementedError

    @capability(idempotent=True)
    def write(self, key: str, value: int = 1) -> bool:
        raise NotImplementedError


class Implementation(Contract):
    def read(self, key: str) -> Answer:
        return Answer(1)


class Cached(Implementation):
    pass


def test_contract_is_extracted_from_implementations() -> None:
    assert Contract.contract() == Implementation.contract() == Cached.contract()
    cap = Contract.contract().capability("read")
    assert cap is not None and cap.read_only and cap.idempotent
    assert cap.returns == f"{__name__}:Answer"
    assert cap.params == ("key",)
    assert Cached.implements(Contract)


def test_different_flags_are_an_import_error() -> None:
    with pytest.raises(TypeError, match="contract flags"):

        class Invalid(Contract):
            @capability()
            def read(self, key: str) -> Answer:
                return Answer(0)


def test_store_round_trip_and_null_cache(tmp_path: Path) -> None:
    store = DriverStore(tmp_path)
    assert store.get("missing") is None
    store.put("../outside", {"items": [1, 2]})
    assert DriverStore(tmp_path).get("../outside") == {"items": [1, 2]}
    assert store.key({"a": 1, "b": 2}) == store.key({"b": 2, "a": 1})
    store.put("null", None)
    assert store.get_or("null", lambda: pytest.fail("cached null recomputed")) is None
    assert store.get_or("new", lambda: 42) == 42
    assert not list(tmp_path.glob(".write-*"))


def test_fake_plain_answer_dataclass_calls_and_store(tmp_path: Path) -> None:
    driver = fake(Contract, {"read": {"value": 42}, "write": True})
    assert isinstance(driver, Contract)
    driver.store = DriverStore(tmp_path)
    assert driver.read("a") == Answer(42)
    assert driver.write(key="a") is True
    assert driver.calls == [("read", {"key": "a"}), ("write", {"key": "a", "value": 1})]
    assert len((tmp_path / "calls.jsonl").read_text().splitlines()) == 2


def test_fake_sequence_and_errors() -> None:
    driver = cast(
        Contract,
        fake(
            Contract, {"read": {"$sequence": [{"value": 1}, {"$raise": "offline"}, {"value": 3}]}}
        ),
    )
    assert driver.read("a") == Answer(1)
    with pytest.raises(DriverError, match="offline"):
        driver.read("a")
    assert driver.read("a") == driver.read("a") == Answer(3)
    with pytest.raises(DriverError, match="no fake answer for write"):
        driver.write("a")
    with pytest.raises(DriverError, match="nope"):
        cast(Contract, fake(Contract, {"read": {"$raise": "nope"}})).read("a")


def test_fake_yaml_and_invalid_script(tmp_path: Path) -> None:
    path = tmp_path / "answers.yaml"
    path.write_text("answers:\n  read: {value: 9}\n")
    assert cast(Contract, fake(Contract, from_yaml=path)).read("a") == Answer(9)
    with pytest.raises(ValueError):
        fake(Contract, {}, path)
    path.write_text("[]")
    with pytest.raises(ValueError, match="answers mapping"):
        fake(Contract, from_yaml=path)
    with pytest.raises(ValueError, match="unknown fake"):
        fake(Contract, {"oops": 1})
    with pytest.raises(DriverError, match="nonempty"):
        cast(Contract, fake(Contract, {"read": {"$sequence": []}})).read("a")


def test_result_helpers() -> None:
    assert Result.fail("empty").code == 1
    assert Result.fail("empty").reason == "failed"
    assert Result.skip("not applicable").skipped
    assert Result.skip("not applicable").message == "not applicable"
    assert not Result().skipped


def test_store_masking(tmp_path: Path) -> None:
    store = DriverStore(tmp_path, mask=lambda text: text.replace("private", "***"))
    store.put("x", {"value": "private"})
    assert store.get("x") == {"value": "***"}
    store.record_call("read", {"key": "private"})
    assert json.loads((tmp_path / "calls.jsonl").read_text())[1] == {"key": "***"}


def test_store_masks_values_with_non_ascii_secrets(tmp_path: Path) -> None:
    from skein.env.masking import Masker

    store = DriverStore(tmp_path, Masker(["geheimnisß€x"]).mask)
    store.put("k", {"v": "geheimnisß€x", "geheimnisß€x": 1})
    text = (store._path("k")).read_text(encoding="utf-8")
    assert "geheimnis" not in text
    assert store.get("k") == {"v": "***", "***": 1}


def test_store_records_and_masks_dataclass_arguments(tmp_path: Path) -> None:
    @dataclass(frozen=True)
    class Question:
        name: str
        options: tuple[str, ...]

    store = DriverStore(tmp_path, mask=lambda text: text.replace("private", "***"))
    store.record_call("ask", {"questions": [Question("private", ("a", "private"))]})
    [line] = (tmp_path / "calls.jsonl").read_text().splitlines()
    assert json.loads(line) == ["ask", {"questions": [{"name": "***", "options": ["a", "***"]}]}]
    with pytest.raises(TypeError, match="not JSON serializable"):
        store.record_call("ask", {"questions": object()})


def test_a_fake_builds_the_declared_tuples() -> None:
    from skein.sdk.fakes import build_value

    built = build_value([{"value": 1}, {"value": 2}], tuple[Answer, ...])
    assert built == (Answer(1), Answer(2))
    assert build_value([{"value": 1}, "x"], tuple[Answer, str]) == (Answer(1), "x")
    assert build_value([1], tuple[int, int]) == [1]  # not what is declared: left as it is
