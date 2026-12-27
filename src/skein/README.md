# skein

The source of the Skein core, the installable Python package. Skein runs flow files (`.skein`) as steps. The specification is in [docs/](../../docs/README.md); how to use it is in the [root README](../../README.md).

## Contents

| Name | What it is |
|---|---|
| `__init__.py` | Public names, imported on first use, and `__version__`. |
| `py.typed` | Marks the package as typed. |
| `api/` | The Python API, class `Skein`. See [README](api/README.md). |
| `builtin/` | Steps the core runs as jobs. See [README](builtin/README.md). |
| `cli/` | The `skein` command. See [README](cli/README.md). |
| `engine/` | The run loop. See [README](engine/README.md). |
| `env/` | `skein.toml`, environment, settings, masking. See [README](env/README.md). |
| `executors/` | Where jobs run: `local`, `inline`. See [README](executors/README.md). |
| `kinds/` | The five kinds. See [README](kinds/README.md). |
| `language/` | Flow text to model. See [README](language/README.md). |
| `lint/` | `skein lint`. See [README](lint/README.md). |
| `look/` | The look of what a command writes: colour, states, tables, failures. See [README](look/README.md). |
| `model/` | Shared data classes and protocols. See [README](model/README.md). |
| `planner/` | Checked plan from a flow. See [README](planner/README.md). |
| `registry/` | Loads steps, drivers, kinds, executors. See [README](registry/README.md). |
| `rows/` | Reads list files. See [README](rows/README.md). |
| `sdk/` | What step and driver authors use. See [README](sdk/README.md). |
| `services/` | Core services: the log and the tracer. See [README](services/README.md). |
| `storage/` | Run store and run folder. See [README](storage/README.md). |
| `testing/` | Test helpers and pytest plugin. See [README](testing/README.md). |
| `tracing.py` | `python -m skein.tracing`: follows a run and gives its spans to a tracer. The engine starts it ([docs/17](../../docs/17-settings-and-services.md#tracing)). |
| `wiki/` | `skein docs`. See [README](wiki/README.md). |
| `worker/` | Runs one step job. See [README](worker/README.md). |

## Use

```console
uv run python -c 'import skein; print(skein.__version__, skein.INTERFACE)'
```

## Dependencies

- Outside the standard library the core depends on PyYAML only ([pyproject.toml](../../pyproject.toml)).
- [tests/](../../tests/README.md), [examples/](../../examples/skein_sample/README.md) and step and driver packages depend on it.

## Rules

- Static imports point down only. From top to bottom: `cli`; `lint`, `wiki`; `testing`; `api`; `planner`, `engine`; `registry`; `kinds`, `executors`, `tracing`; `worker`, `services`, `builtin`; `rows`; `sdk`; `language`, `env`, `storage`; `look`; `model`. Packages in one group do not import each other.
- The registry loads kinds and executors through entry points only.
- The engine, kinds, planner and API do not import `rows`.
- The contracts are in [pyproject.toml](../../pyproject.toml). Check them with `uv run lint-imports`.
- mypy runs in strict mode on this folder (`uv run mypy src`).

## Test

```console
uv run pytest tests/unit -q
```
