# skein.kinds

The five kinds. A kind says when and how a line runs; the keyword of the line chooses it.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `base.py` | `BaseKind` and shared parts. |
| `attempts.py` | The attempt loop of a step line (retries) and its hook jobs. |
| `start.py` | `StartKind`: `START`. |
| `task.py` | `TaskKind`: `GIVEN`, `WHEN`, `THEN`. |
| `wait.py` | `WaitKind`: `WAIT`. |
| `watch.py` | `WatchKind`: `WATCH`. |
| `scenario.py` | `ScenarioKind`: `RUN`, `GO`, `RETURN`, `FAIL`, and outlines. |

## Use

The kinds are registered in the entry point group `skein.kinds`:

```console
uv run skein list kinds
```

## Dependencies

- Imports: `skein.builtin`, `skein.sdk`, `skein.model`.
- Imported by: `skein.engine`. The registry loads the classes by entry point, not by import.

## Rules

- A kind reaches the engine through the `Runtime` protocol in `skein.model.protocols`.
- `skein.registry` must not import this package.
- A kind never imports `skein.rows` directly.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/kinds -q
```
