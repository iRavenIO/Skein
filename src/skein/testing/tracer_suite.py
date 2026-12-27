"""`tracer_contract`: what every tracer must do (docs/18 · Tracer packages)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from skein.model.spans import SPAN_KINDS, Span
from skein.sdk.tracers import Tracer, config_of

TRACE = "0af7651916cd43dd8448eb211c80319c"
ATTRIBUTES: dict[str, Any] = {
    "skein.binding": "model",
    "skein.line": 4,
    "skein.duration": 1.5,
    "skein.safe": True,
    "skein.nothing": None,
    "skein.dropped": ["top_p", "seed"],
    "skein.settings": {"model": "small", "retry": {"max": 3}},
    "skein.request": {"messages": [{"role": "user", "content": "Grüße,\n„Welt“ 🧵"}]},
    "skein.answer": "x" * 70_000,
}


def one_trace() -> list[Span]:
    """A span of each kind, the inner ones first, as a run gives them."""
    ids = [f"{number:016x}" for number in range(1, len(SPAN_KINDS) + 1)]
    return [
        Span(
            TRACE,
            span_id,
            ids[index - 1] if index else None,
            kind,
            f"the {kind}",
            f"2026-12-24T10:00:0{index}.250000+00:00",
            f"2026-12-24T10:00:{30 - index}+00:00",
            "error" if kind == "retry" else "ok",
            copy.deepcopy(ATTRIBUTES),
        )
        for index, (span_id, kind) in reversed(list(enumerate(zip(ids, SPAN_KINDS, strict=True))))
    ]


def tracer_contract(
    make_tracer: Callable[[], Tracer],
    *,
    settings: Mapping[str, Any] | None = None,
    broken: Mapping[str, Any] | None = None,
) -> type:
    """A test class for a tracer. `settings`: the values of its `Config` with which it can send,
    such as the address of a receiver in the test. `broken`: values with which it cannot."""

    class Contract:
        @pytest.fixture
        def given(self, tmp_path: Path) -> dict[str, Any]:
            return {**(settings or {}), "run_dir": str(tmp_path)}

        def test_it_has_a_name_and_export(self) -> None:
            tracer = make_tracer()
            assert isinstance(tracer, Tracer), "it has no name and export"
            assert isinstance(tracer.name, str) and tracer.name
            config_of(tracer)  # a `Config` that is no Settings class raises

        def test_it_takes_every_kind_of_span(self, given: dict[str, Any]) -> None:
            make_tracer().export(one_trace(), given)

        def test_it_takes_one_span_at_a_time(self, given: dict[str, Any]) -> None:
            tracer = make_tracer()
            for span in one_trace():
                tracer.export([span], given)

        def test_it_takes_no_span(self, given: dict[str, Any]) -> None:
            make_tracer().export([], given)

        def test_the_same_spans_can_come_again(self, given: dict[str, Any]) -> None:
            """The answer of the first time was lost, or another process goes on."""
            make_tracer().export(one_trace(), given)
            make_tracer().export(one_trace(), given)

        def test_it_changes_nothing_that_it_gets(self, given: dict[str, Any]) -> None:
            spans, before = one_trace(), dict(given)
            make_tracer().export(spans, given)
            assert spans == one_trace() and given == before
            json.dumps([span.attributes for span in spans])

        if broken is not None:

            def test_it_says_when_it_cannot_send(self, given: dict[str, Any]) -> None:
                with pytest.raises(Exception):  # noqa: B017 - any exception means "not sent"
                    make_tracer().export(one_trace(), {**given, **(broken or {})})

    return Contract
