# skein_sample package

The Python package of the [Skein sample](../README.md): driver contracts and steps. [pyproject.toml](../pyproject.toml) registers them in the entry point groups `skein.drivers` and `skein.steps`.

## Contents

| Name | What it is |
|---|---|
| `__init__.py` | `SKEIN_INTERFACE` and `__version__`. |
| `drivers.py` | The contracts `GitLab`, `Model` and `Chat`, and their answer types `Classification`, `Score`, `Verdict`. |
| `steps/` | The steps. See [steps/README.md](steps/README.md). |

## Use

A project uses the package by name in `skein.toml`, as in [skein.toml](../skein.toml). From the repository root:

```console
uv run skein list drivers
uv run skein list steps
```

## Dependencies

- Imports `skein` only.
- The development environment of the core installs it (`skein-sample` in [pyproject.toml](../../../pyproject.toml)), and tests import it.

## Rules

- There is no real implementation of a driver here, only contracts.
- `SKEIN_INTERFACE` must match the interface of the core, or the package is refused (`R008`).

## Test

```console
uv run pytest tests/contract -q
uv run pytest examples/skein_sample/tests -q
```
