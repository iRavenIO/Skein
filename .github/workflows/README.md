# GitHub workflows

The workflow of this repository. It runs only when someone starts it by hand (`workflow_dispatch`). The gate is `make check` here, and `make check-all` in the workspace, on the Mac.

## Contents

| File | What it does |
|---|---|
| `ci.yml` | The job `check`: on `ubuntu-latest`, for Python 3.11, 3.12 and 3.13, runs `uv sync --locked` and `make check`. |

## Use

`make check` is defined in the [Makefile](../../Makefile): ruff check, ruff format check, mypy on `src` and on `tests`, import-linter, pytest. The same steps run on your machine, from the repository root:

```console
uv sync --locked
make check
```

One step alone, for example the import contracts:

```console
uv run lint-imports
```

## Dependencies

- Depends on the [Makefile](../../Makefile), [pyproject.toml](../../pyproject.toml) and `uv.lock`.
- Uses the actions `actions/checkout@v4` and `astral-sh/setup-uv@v6`.

## Rules

- `uv sync --locked` fails when `uv.lock` is out of date.
- `uv.lock` must point at public PyPI only (`tests/test_lock_file.py`).
- A failure on one Python version does not cancel the others (`fail-fast: false`).

## Test

```console
uv run pytest tests/test_lock_file.py -q
```
