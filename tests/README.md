# tests

The tests of the core. There are three levels ([docs/12](../docs/12-testing.md)): unit tests (one module, no processes), flow tests (whole runs with the inline executor and fakes) and smoke tests (the real CLI and subprocesses).

## Contents

| Name | What it is |
|---|---|
| `__init__.py` | Package marker. |
| `conftest.py` | Shared fixtures: retry delays are recorded instead of slept; kept run folders go under the pytest temp folder. |
| `contract/` | The sample fakes satisfy their driver contracts. [README](contract/README.md). |
| `data/` | Run folders made by older versions, and other test data. |
| `docs/` | The language reference is complete. [README](docs/README.md). |
| `features/` | Whole runs. [README](features/README.md). |
| `look/` | What each command writes, against saved answers. [README](look/README.md). |
| `smoke/` | The real CLI. [README](smoke/README.md). |
| `support/` | Shared helpers. [README](support/README.md). |
| `test_design_pages.py` | The pages follow the design: the logo, the order of the README, the diagrams. |
| `test_docs_examples.py` | The code examples in the docs parse: every `skein` block, and the skein.toml of docs/11. |
| `test_lock_file.py` | uv.lock must point at public PyPI only. |
| `test_matrix_complete.py` | Every row of the test matrix in docs/12 has a test, and every row test names a real row. |
| `unit/` | One module at a time. [README](unit/README.md). |

## Use

From the repository root, one level at a time:

```console
uv run pytest tests/unit -q
uv run pytest tests/features -q
uv run pytest tests/smoke -q
```

`make check` runs them all with the other checks, except the tests with the marker `speed`. `make speed` runs those.

## Dependencies

- `skein`, the `skein_sample` package and pytest.
- [CI](../.github/workflows/README.md) runs them.

## Rules

- A bug fix starts with a test that fails on the current code.
- Never weaken or delete a test to make it pass.
- The marker `smoke` is for tests that run the real CLI and subprocesses.
- The marker `speed` is for tests that measure time.

## Test

```console
uv run pytest tests/test_lock_file.py tests/test_matrix_complete.py -q
```
