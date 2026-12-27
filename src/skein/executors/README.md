# skein.executors

Where step jobs run. `local` starts a subprocess for each job. `inline` runs it in the same process, for tests.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `base.py` | `BaseExecutor`: shared helpers, and the command and variables of a worker. |
| `local.py` | `LocalExecutor`: each job in a subprocess. |
| `inline.py` | `InlineExecutor`: jobs in-process. |

## Use

Both are registered in the entry point group `skein.executors`:

```console
uv run skein list executors
```

This lists the executor instances of the project. A `skein.toml` sets them under `[executors.<name>]`.

## Dependencies

- Imports: `skein.worker`, `skein.storage`, `skein.env`, `skein.sdk`, `skein.model`.
- Imported by: `skein.api`, `skein.engine` and `skein.testing`. The registry loads the classes by entry point, not by import.

## Rules

- `skein.registry` must not import this package.
- The inline executor does not test environment isolation, timeouts by signal or crash handling. The smoke tests do (docs/12).
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/executors -q
```
