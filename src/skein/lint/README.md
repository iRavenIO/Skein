# skein.lint

`skein lint`: checks a package against the interface ([docs/18](../../../docs/18-interface-and-packages.md)). Problem codes start with `L`.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | `lint` and `lint_folder`. |
| `package.py` | Package rules `L001` to `L005`. |
| `steps.py` | Step rules `L010` to `L016`. |
| `drivers.py` | Driver rules `L020` to `L028`. |
| `worker.py` | The lint process, `python -m skein.lint.worker <folder>`, which prints the problems as JSON. |

## Use

```console
uv run skein lint examples/skein_sample
```

Prints `examples/skein_sample: ok`.

## Dependencies

- Imports: `skein.testing`, `skein.registry`, `skein.worker`, `skein.sdk`, `skein.model`.
- Imported by: `skein.cli`.

## Rules

- It shares a layer with `skein.wiki`; the two do not import each other.
- `worker.py` runs in its own process.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/lint -q
```
