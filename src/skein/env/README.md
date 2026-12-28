# skein.env

Configuration from `skein.toml`, environment variables, driver settings, and masking of secrets.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | Package docstring only. |
| `config.py` | Loads `skein.toml` into `ProjectConfig`. |
| `places.py` | The tables `[executors]` and `[store]` of `skein.toml`: `ExecutorInstance` and what goes together. |
| `services.py` | The tables `[services.<name>]` of `skein.toml`: `ServiceTable`. |
| `tracing.py` | The table `[tracing]` of `skein.toml`: `TracingTable`. |
| `resolve.py` | Resolves environment variables: shell, then `--env` file, then `[env]`. |
| `settings.py` | Resolves settings: the YAML file, then the environment, then the default (docs/17). |
| `masking.py` | `Masker`: the set of secrets and their replacement with `***`. |
| `clean.py` | Control characters in the text of others: `clean` for `Driver.excerpt`, and where the masker looks too. |

## Use

```console
uv run python -c 'from skein.env.masking import Masker; print(Masker(["s3cret-value"]).mask("token s3cret-value"))'
```

Prints `token ***`.

## Dependencies

- Imports: `skein.model`.
- Imported by: `skein.api`, `skein.cli`, `skein.engine`, `skein.executors`, `skein.planner`, `skein.registry`, `skein.services`, `skein.testing`, `skein.worker`.

## Rules

- It is a low layer: it imports only `skein.model`.
- `Masker` hides a secret also in its base64, URL-encoded and JSON-escaped forms, for secrets of 4 or more characters.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/env -q
```
