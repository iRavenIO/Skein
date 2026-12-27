# skein.registry

Finds and loads steps, drivers, kinds and executors, and reads the settings and secrets of a project.

It is one package of the Skein core. The [overview of the packages](../README.md) shows the others.

## Contents

| File | What it does |
|---|---|
| `__init__.py` | The class `Registry`. |
| `discover.py` | Finds project folders and entry points. |
| `package.py` | Loads a step or driver package from its folder. |
| `sources.py` | Step sources and which one wins. |
| `places.py` | The file and line of the source of a step, for editors. |
| `bindings.py` | Driver bindings from `skein.toml`. |
| `interface.py` | Compares the `SKEIN_INTERFACE` of a package with that of the core (`R008`). |
| `services.py` | The classes of `[services.<name>]` and their resolved settings. |
| `settings.py` | Resolved settings of the driver bindings a plan uses. |
| `variables.py` | The variables of the environment that the settings of a binding or a service name. |
| `secrets.py` | The secrets that the lines of a plan read. |
| `schemas.py` | JSON schemas of a step, checked against the bound driver before a run. |
| `project.py` | Typed settings of a project from `config/schema.py`. |
| `remote.py` | Existence and fingerprint of the URIs of a run, asked once. |
| `stores.py` | The run store of the project: the plugin of its scheme and the settings it gets. |
| `catalog.py` | The data behind `list`, `describe` and `catalog`. |

## Use

```console
uv run python -c 'from skein.env.config import load_config; from skein.registry import Registry; r = Registry(load_config("examples/quickstart"), "examples/quickstart"); print(sorted(r.kinds), r.problems)'
```

## Dependencies

- Imports: `skein.builtin`, `skein.services`, `skein.env`, `skein.sdk`, `skein.model`.
- Imported by: `skein.api`, `skein.cli`, `skein.engine`, `skein.lint`, `skein.planner`, `skein.wiki`.

## Rules

- It loads kinds and executors through entry points only. An import of `skein.kinds` or `skein.executors` breaks a contract.
- Load problems are collected in `Registry.problems`.
- The import-linter contracts in [pyproject.toml](../../../pyproject.toml) set this; check with `uv run lint-imports`.

## Test

```console
uv run pytest tests/unit/registry -q
```
