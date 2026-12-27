"""A key of `skein.toml` that no code reads is a problem, not silence."""

from __future__ import annotations

from pathlib import Path

import pytest

from skein.env.config import load_config

FAKE = '[drivers.model]\nuse = "fake:fixtures/model.yaml"\ncontract = "a.b:Model"\n'


def problems(root: Path, text: str) -> list[tuple[str, str, int, str]]:
    (root / "skein.toml").write_text(text)
    return [
        (p.code, p.message, p.location.line if p.location else 0, p.hint or "")
        for p in load_config(root).problems
    ]


def test_a_key_of_a_driver_that_no_code_reads(tmp_path: Path) -> None:
    text = FAKE + 'endpoint_url = "http://localhost:1"\n'
    [(code, message, line, hint)] = problems(tmp_path, text)
    assert (code, message, line) == ("C002", "drivers.model.endpoint_url: unknown setting", 4)
    assert "config/drivers/model.yaml" in hint


def test_the_line_is_that_of_the_table_and_the_hint_follows_the_config_folder(
    tmp_path: Path,
) -> None:
    text = (
        '[skein]\nconfig = "conf"\n'
        + FAKE
        + '[drivers.other]\nuse = "fake:fixtures/o.yaml"\ncontract = "a.b:O"\nregion="x"\n'
    )
    [(_, _, line, hint)] = problems(tmp_path, text)
    assert line == 9 and "conf/drivers/other.yaml" in hint


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[use]\nstep = ["steps/"]\n', "use.step"),
        ('[needs]\ndefaults = ["gpu"]\n', "needs.defaults"),
        ('[inputs]\nenvironment = { a = "A" }\n', "inputs.environment"),
        ('[executors.local]\ntype = "local"\noffer = ["gpu"]\n', "executors.local.offer"),
        ('[steps.build]\ntimeouts = "1s"\n', "steps.build.timeouts"),
        ("[steps.build]\nretry = { attempt = 2 }\n", "steps.build.retry.attempt"),
    ],
)
def test_the_other_tables(tmp_path: Path, text: str, key: str) -> None:
    [(code, message, _, _)] = problems(tmp_path, text)
    assert (code, message) == ("C002", f"{key}: unknown setting")


def test_what_is_read_is_no_problem(tmp_path: Path) -> None:
    text = (
        FAKE
        + 'env = { A = "B" }\noptions = { x = 1 }\n'
        + '[drivers.fast]\nextends = "model"\n'
        + '[executors]\norder = ["local"]\n'
        + '[executors.local]\ntype = "local"\noffers = []\noptions = {}\ntags = {}\n'
        + 'store = "direct"\nproject = "mounted"\nsecrets = {}\n'
        + '[steps.build]\nneeds = []\ndefault_needs = true\ntimeout = "1s"\n'
        + 'retry = { attempts = 2, delay = "1s", max_delay = "2s", backoff = 1.5, '
        + 'retry_on = ["error"], unsafe_ok = true }\n'
    )
    assert problems(tmp_path, text) == []
