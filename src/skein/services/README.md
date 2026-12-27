# skein.services

The settings of the core's own services: the log and the tracer.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `log.py` | `LogSettings`, `sink_class` and `resolve_log`: the settings at `services.log`. |
| `tracing.py` | `Tracing` and `resolve_tracing`: the tracer that `[tracing]` names, and its settings at `services.tracing`. |

## Use

```console
uv run python -c 'from pathlib import Path; from skein.services.log import resolve_log; print(resolve_log(Path("."), Path("config"), {})[0])'
```

Prints the defaults. `uv run skein config` shows the same values with their source.

## Dependencies

- Imports: `skein.storage`, `skein.env`, `skein.sdk`, `skein.model`.
- Imported by: `skein.api`, `skein.engine`, `skein.registry`.

## Rules

- Settings come from a YAML file, then the environment, then the default ([docs/17](../../../docs/17-settings-and-services.md)).
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/services -q
```
